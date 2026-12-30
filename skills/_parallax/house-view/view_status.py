"""House view status — operator-agnostic, deterministic helper.

Computes the current state of the active house view (active / warning /
critical / expired / not_yet_effective / malformed / none) and a banner
string that consumer skills surface to the user.

Why this exists separately from `loader.md`:
the date arithmetic and threshold logic must be deterministic across
operator LLMs (Claude / GPT / Gemini). Markdown instructions can drift
or get skipped under context pressure; a one-line shell call to this
module returns the same banner every time. The CLI also checks that the view
still matches its prose, for the same reason: a model that writes its own hash
code can get it wrong and drop a valid view.

CLI:
    python -m view_status                       # prints banner
    python -m view_status --json                # prints JSON status
    python -m view_status --exit-code-by-state  # nonzero on expired/malformed
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import yaml

DEFAULT_DIR = Path("~/.parallax/active-house-view").expanduser()
CRITICAL_DAYS = 10
WARNING_DAYS = 14

# View dates are Singapore calendar dates, whatever the operator's own zone.
# Singapore has no daylight saving, so a fixed offset is exact and needs no
# system time-zone database.
VIEW_TZ = timezone(timedelta(hours=8), "SGT")


def view_date(moment: datetime | None = None) -> date:
    """The house-view calendar date at `moment` (timezone-aware), default now.

    Code that writes `effective_date` and code that compares against it both
    call this, so a view saved now is in effect now.
    """
    if moment is None:
        moment = datetime.now(VIEW_TZ)
    if moment.tzinfo is None:
        raise ValueError("view_date needs a timezone-aware datetime")
    return moment.astimezone(VIEW_TZ).date()


@dataclass(frozen=True)
class ViewStatus:
    state: str
    view_name: str | None
    effective_date: str | None
    valid_through: str | None
    days_remaining: int | None
    banner: str
    suggestion: str | None
    tilts_apply: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


MAX_EXPIRE_DAYS = 36_500   # a larger number is a typing error, and can overflow the date


def _resolve_dir(explicit: Path | None) -> Path:
    if explicit is not None:
        return explicit
    env = os.environ.get("PARALLAX_HOUSE_VIEW_DIR")
    return Path(env).expanduser() if env else DEFAULT_DIR


# What yaml.safe_load can raise on hostile or hand-edited text besides
# YAMLError: an impossible date or a bad !!int/!!float tag (ValueError), a bad
# !!timestamp (AttributeError/TypeError), very deep nesting (RecursionError).
YAML_PARSE_ERRORS = (yaml.YAMLError, ValueError, TypeError, AttributeError, RecursionError,
                     OverflowError)


class ViewYamlError(ValueError):
    """A parsed document that is cyclic or too large to walk."""


# Cap on parsed nodes visited, counting every alias expansion. A real view is a
# few thousand nodes; a few hundred bytes of nested aliases can expand to
# billions, which would hang the hash while the view lock is held.
_MAX_YAML_NODES = 200_000
# A real view nests a handful of levels; this keeps every later recursive walk
# (the hash's _strip_empty, yaml dumps) far from Python's recursion limit.
_MAX_YAML_DEPTH = 64


class _ViewLoader(yaml.SafeLoader):
    """SafeLoader that refuses YAML merge keys (``<<``) and repeated keys.

    PyYAML expands merges inside the parser, before any check of ours can run,
    and a few hundred bytes of nested merges take seconds per level. Neither
    ``yaml.safe_dump`` nor any writer here emits a merge key.
    """

    def flatten_mapping(self, node):  # noqa: D401 - PyYAML hook
        seen = set()
        for key_node, _ in node.value:
            # PyYAML keeps the last of two equal keys, and a person or a model reads the first.
            if isinstance(key_node, yaml.ScalarNode):
                if (key_node.tag, key_node.value) in seen:
                    raise yaml.constructor.ConstructorError(
                        None, None, f"the key {key_node.value!r} appears twice", key_node.start_mark
                    )
                seen.add((key_node.tag, key_node.value))
            if key_node.tag == "tag:yaml.org,2002:merge":
                raise yaml.constructor.ConstructorError(
                    None, None, "YAML merge keys (<<) are not accepted", key_node.start_mark
                )
        return super().flatten_mapping(node)


# YAML 1.1 reads a scalar like 1:0:0:...:0 (plain, or tagged !!int/!!float)
# as a base-60 number, and PyYAML builds it in quadratic time inside the parse,
# while the view lock is held. No writer here emits base-60 numbers, so they are
# refused outright before any number is built. Refusing (rather than loading
# them as strings) also keeps such a value out of view.yaml, where every other
# reader would still parse it the slow way.
def _refuse_base_60(constructor_name: str):
    base = getattr(yaml.SafeLoader, constructor_name)

    def construct(self, node):
        if isinstance(node.value, str) and ":" in node.value:
            raise yaml.constructor.ConstructorError(
                None, None, "base-60 (sexagesimal) numbers are not accepted", node.start_mark
            )
        return base(self, node)

    return construct


_ViewLoader.add_constructor("tag:yaml.org,2002:int", _refuse_base_60("construct_yaml_int"))
_ViewLoader.add_constructor("tag:yaml.org,2002:float", _refuse_base_60("construct_yaml_float"))


def load_yaml(text: str) -> Any:
    return yaml.load(text, Loader=_ViewLoader)  # noqa: S506 - SafeLoader subclass


def check_bounded(obj: Any, label: str) -> None:
    """Reject a parsed document that is cyclic or expands past the node cap.

    Aliases are legal YAML and ``yaml.safe_dump`` can emit them, so they are
    not refused outright; what is refused is a self-reference (which would
    recurse forever in the hash) or an expansion too large to hash.
    """
    visited = 0
    stack: list[tuple[Any, frozenset[int]]] = [(obj, frozenset())]
    while stack:
        node, path = stack.pop()
        visited += 1
        if visited > _MAX_YAML_NODES:
            raise ViewYamlError(
                f"{label} expands to more than {_MAX_YAML_NODES} nodes (YAML aliases?)"
            )
        if isinstance(node, (dict, list, tuple, set, frozenset)):
            if id(node) in path:
                raise ViewYamlError(f"{label} refers to itself (a recursive YAML alias)")
            if len(path) >= _MAX_YAML_DEPTH:
                raise ViewYamlError(f"{label} nests deeper than {_MAX_YAML_DEPTH} levels")
            inner = path | {id(node)}
            children = node.values() if isinstance(node, dict) else node
            stack.extend((child, inner) for child in children)


def _parse_date(s: Any) -> date | None:
    if isinstance(s, date):   # YAML reads an unquoted date as one
        return _day(s) if isinstance(s, datetime) else s
    if not isinstance(s, str):
        return None
    try:
        return date.fromisoformat(s)
    except ValueError:
        pass
    try:
        return _day(datetime.fromisoformat(s.replace("Z", "+00:00")))
    except ValueError:
        return None


def _day(moment: datetime) -> date:
    try:
        return view_date(moment) if moment.tzinfo else moment.date()
    except OverflowError:   # the last day Python can hold, already past midnight in Singapore
        return moment.date()


def _banner_text(value: Any) -> str:
    """The view's own text on one line and capped, because the banner is shown word for word."""
    return "".join(c if c.isprintable() else " " for c in str(value)[:120]).strip()


def _no_view(view_dir: Path) -> bool:
    """True only when the folder holds no view. A folder that cannot be read, or a broken link, may hold one."""
    if any(os.path.islink(p) and not os.path.exists(p) for p in (view_dir, *view_dir.parents)):
        return False
    for name in ("view.yaml", "prose.md"):
        try:
            (view_dir / name).lstat()
            return False
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError:
            return False
    return True


def compute_status(
    view_dir: Path | None = None,
    today: date | None = None,
) -> ViewStatus:
    today = today or view_date()
    view_dir = _resolve_dir(view_dir)
    view_path = view_dir / "view.yaml"

    if _no_view(view_dir):
        return ViewStatus(
            state="none",
            view_name=None,
            effective_date=None,
            valid_through=None,
            days_remaining=None,
            banner="No active house view. Run `/parallax-load-house-view` to set one.",
            suggestion=None,
            tilts_apply=False,
        )

    try:
        view = load_yaml(view_path.read_text(encoding="utf-8")) or {}
        check_bounded(view, "view.yaml")
        meta = view.get("metadata") or {}
        if not meta:
            raise ViewYamlError("no metadata")
        view_name = meta.get("view_name")
        view_name = str(view_name) if isinstance(view_name, (str, date)) else None
    except (OSError, *YAML_PARSE_ERRORS) as e:
        # Clearing is for a damaged file. One that only cannot be opened may be a good view.
        fix = ("Check that the file and its folder can be opened." if isinstance(e, OSError) else
               "Run `/parallax-load-house-view --clear`, which archives it first, then load the view again.")
        return ViewStatus(
            state="malformed",
            view_name=None,
            effective_date=None,
            valid_through=None,
            days_remaining=None,
            banner=(
                f"! House view at {view_path} is unreadable ({type(e).__name__}). Tilts NOT applied. "
                + fix
            ),
            suggestion="Repair or re-load.",
            tilts_apply=False,
        )

    effective = _parse_date(meta.get("effective_date"))
    valid_through = _parse_date(meta.get("valid_through"))
    auto_expire_days = meta.get("auto_expire_days")
    if effective is not None and effective.year > 9000:
        auto_expire_days = None   # adding days would pass the last date Python can hold
    name_disp = _banner_text(view_name or "") or "unnamed"

    unread = [field for field, day in (("effective_date", effective), ("valid_through", valid_through))
              if day is None and meta.get(field) not in (None, "")]
    if unread:
        return ViewStatus(
            state="malformed",
            view_name=view_name,
            effective_date=None,
            valid_through=None,
            days_remaining=None,
            banner=(
                f"! House view '{name_disp}' has a date that cannot be read ({', '.join(unread)}). "
                "Tilts NOT applied. Run `/parallax-load-house-view --edit`."
            ),
            suggestion="Write the date as YYYY-MM-DD.",
            tilts_apply=False,
        )

    if effective is None and valid_through is None:
        return ViewStatus(
            state="malformed",
            view_name=view_name,
            effective_date=None,
            valid_through=None,
            days_remaining=None,
            banner=(
                f"! House view '{name_disp}' is missing both effective_date and valid_through. "
                "Tilts NOT applied. Run `/parallax-load-house-view --edit`."
            ),
            suggestion="Repair window before tilts can apply.",
            tilts_apply=False,
        )

    if valid_through is not None:
        expiry = valid_through
    elif effective is not None and isinstance(auto_expire_days, int) and 0 < auto_expire_days <= MAX_EXPIRE_DAYS:
        expiry = effective + timedelta(days=auto_expire_days)
    else:
        return ViewStatus(
            state="malformed",
            view_name=view_name,
            effective_date=meta.get("effective_date"),
            valid_through=None,
            days_remaining=None,
            banner=(
                f"! House view '{name_disp}' lacks `valid_through` and a usable `auto_expire_days`. "
                "Tilts NOT applied. Run `/parallax-load-house-view --edit`."
            ),
            suggestion="Set valid_through.",
            tilts_apply=False,
        )

    if effective is not None and today < effective:
        return ViewStatus(
            state="not_yet_effective",
            view_name=view_name,
            effective_date=meta.get("effective_date"),
            valid_through=expiry.isoformat(),
            days_remaining=(expiry - today).days,
            banner=(
                f"House view '{name_disp}' becomes effective on {effective.isoformat()}. "
                "Running without tilts until then."
            ),
            suggestion=None,
            tilts_apply=False,
        )

    days_remaining = (expiry - today).days

    if days_remaining < 0:
        return ViewStatus(
            state="expired",
            view_name=view_name,
            effective_date=meta.get("effective_date"),
            valid_through=expiry.isoformat(),
            days_remaining=days_remaining,
            banner=(
                f"! House view '{name_disp}' expired {-days_remaining} day(s) ago "
                f"({expiry.isoformat()}). Tilts NOT applied. "
                "Run `/parallax-load-house-view --extend` or load a fresh view."
            ),
            suggestion="Refresh required.",
            tilts_apply=False,
        )

    if days_remaining < CRITICAL_DAYS:
        plural = "" if days_remaining == 1 else "s"
        return ViewStatus(
            state="critical",
            view_name=view_name,
            effective_date=meta.get("effective_date"),
            valid_through=expiry.isoformat(),
            days_remaining=days_remaining,
            banner=(
                f"⚠ Active view '{name_disp}' expires in {days_remaining} day{plural} "
                f"({expiry.isoformat()}). Have you received an updated CIO view? "
                "Run `/parallax-load-house-view` to refresh."
            ),
            suggestion="Ask CIO/IC for an updated view.",
            tilts_apply=True,
        )

    if days_remaining < WARNING_DAYS:
        return ViewStatus(
            state="warning",
            view_name=view_name,
            effective_date=meta.get("effective_date"),
            valid_through=expiry.isoformat(),
            days_remaining=days_remaining,
            banner=(
                f"Active view '{name_disp}' expires in {days_remaining} days "
                f"({expiry.isoformat()}); consider refreshing soon."
            ),
            suggestion=None,
            tilts_apply=True,
        )

    return ViewStatus(
        state="active",
        view_name=view_name,
        effective_date=meta.get("effective_date"),
        valid_through=expiry.isoformat(),
        days_remaining=days_remaining,
        banner=(
            f"Active house view: '{name_disp}' — effective {effective.isoformat() if effective else 'now'} "
            f"through {expiry.isoformat()} ({days_remaining} days remaining)."
        ),
        suggestion=None,
        tilts_apply=True,
    )


def _is_empty(v: Any) -> bool:
    """Per schema.yaml §view_hash Rule 2. The bool guard and the numeric-zero
    case are both load-bearing: tilts default to 0 across every pillar, sector
    and region, and `False == 0` in Python."""
    if isinstance(v, bool):
        return False
    if v is None:
        return True
    if isinstance(v, (int, float)) and v == 0:
        return True
    return v == "" or v == [] or v == {}


def _strip_empty(obj: Any) -> Any:
    """Post-order: ALWAYS recurse first, THEN decide whether to drop.

    A container that only becomes empty after its children are stripped must
    still be dropped. Testing before recursing (pre-order) leaves residual
    empty containers and yields a different digest.
    """
    if isinstance(obj, dict):
        out: dict[str, Any] = {}
        for k, v in obj.items():
            v = _strip_empty(v)
            if _is_empty(v):
                continue
            out[k] = v
        return out
    if isinstance(obj, list):
        result = []
        for x in obj:
            y = _strip_empty(x)
            if _is_empty(y):
                continue
            result.append(y)
        return result
    return obj


def compute_view_hash(view: dict[str, Any]) -> str:
    """Canonical ``view_hash`` over the tilts/excludes subtrees.

    Byte-identical to maker._compute_view_hash, stress.compute_view_hash, and
    the oracle in tests/test_view_hash.py. Keep it that way -- any deviation
    breaks hash round-trip for every view already saved.

    Note the body shape: both keys are ALWAYS present and only their VALUES
    are stripped. Stripping the outer dict instead would drop an empty
    ``excludes`` entirely and change the digest.
    """
    body = {
        "tilts": _strip_empty(view.get("tilts", {})),
        "excludes": _strip_empty(view.get("excludes", []) or []),
    }
    canonical = yaml.safe_dump(
        body,
        sort_keys=True,
        default_flow_style=False,
        allow_unicode=True,
        width=1_000_000,
        indent=2,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _normalize_newlines(text: str) -> bytes:
    return text.encode("utf-8").replace(b"\r\n", b"\n").replace(b"\r", b"\n")


def hash_prose_body(body: str) -> str:
    """sha256 of a prose body that has no frontmatter yet.

    For writers that must put the digest INTO the frontmatter they are about
    to prepend. Equals ``compute_prose_body_hash`` of the assembled file.
    """
    return hashlib.sha256(_normalize_newlines(body)).hexdigest()


def compute_prose_body_hash(prose_text: str) -> str:
    """sha256 of the prose body, per schema.yaml "prose_body_hash computation"."""
    data = _normalize_newlines(prose_text)
    marker = b"---\n"
    if data.startswith(marker):
        end = data.find(marker, len(marker))
        if end != -1:
            data = data[end + len(marker):]
    return hashlib.sha256(data).hexdigest()


# A view saved before this moment may lack `prose_body_hash`. The field was required from then on.
PROSE_HASH_REQUIRED_FROM = datetime(2026, 4, 24, tzinfo=timezone.utc)
_LEGACY_NOTE = ("Legacy view: prose body integrity not verified. "
                "Re-pair via `/parallax-load-house-view --re-pair` to enable.")
PROSE_UNREADABLE = ("House view prose.md is missing or cannot be read. Restore the file, or load the view again via "
                    "`/parallax-load-house-view`.")
_INTEGRITY_BANNERS = {
    "drift": ("House view prose and structure are out of sync — re-confirm via "
              "`/parallax-load-house-view --re-pair`. Running without view."),
    "unconfirmed": ("House view extraction was never confirmed by uploader. "
                    "Run `/parallax-load-house-view` to confirm. Running without view."),
}


def _predates_prose_hash(stamp: Any) -> bool:
    try:
        moment = stamp if isinstance(stamp, datetime) else datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return False
    return (moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)) < PROSE_HASH_REQUIRED_FROM


def prose_is_readable(view_dir: Path) -> bool:
    try:
        (view_dir / "prose.md").read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return False
    return True


def check_integrity(view_dir: Path) -> str:
    """"verified", "legacy", "drift" or "unconfirmed" for the view in `view_dir` (loader.md §2)."""
    try:
        view = load_yaml((view_dir / "view.yaml").read_text(encoding="utf-8"))
        check_bounded(view, "view.yaml")
        prose = (view_dir / "prose.md").read_bytes().decode("utf-8")
        front = load_yaml(_normalize_newlines(prose).decode("utf-8").split("---\n")[1])
        meta = view["metadata"]
        paired = (front["paired_yaml_hash"] == compute_view_hash(view)
                  and front.get("version_id") is not None and front["version_id"] == meta.get("version_id"))
        body_hash = front.get("prose_body_hash")
        confirmed = (view.get("extraction") or {}).get("uploader_confirmed") is True
        legacy = body_hash is None and _predates_prose_hash(meta.get("upload_timestamp"))
    except (OSError, LookupError, *YAML_PARSE_ERRORS):
        return "drift"
    if not paired or not (legacy or body_hash == compute_prose_body_hash(prose)):
        return "drift"
    if not confirmed:
        return "unconfirmed"
    return "legacy" if legacy else "verified"


def checked_status(view_dir: Path | None = None) -> tuple[ViewStatus, str | None]:
    """The dated status and the integrity result. A view that fails the check does not apply."""
    view_dir = _resolve_dir(view_dir)
    status = compute_status(view_dir=view_dir)
    if status.state == "none":
        return status, None
    # Checked for an expired view too: attribution reads those, and extending one that changed would approve
    # the change. A date that already blocks the view keeps its state, and the banner says both.
    integrity = check_integrity(view_dir)
    problem = _INTEGRITY_BANNERS.get(integrity)
    if integrity == "drift" and not prose_is_readable(view_dir):
        problem = f"{PROSE_UNREADABLE} Running without view."
    if status.tilts_apply and problem:
        status = replace(status, state="malformed", banner=problem,
                         suggestion="Re-confirm the view.", tilts_apply=False)
    elif status.state in ("expired", "not_yet_effective") and problem:
        status = replace(status, banner=f"{status.banner} {problem}")
    elif status.tilts_apply and integrity == "legacy":
        status = replace(status, banner=f"{status.banner} {_LEGACY_NOTE}")
    return status, integrity


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="House view status (operator-agnostic helper).",
    )
    parser.add_argument(
        "--dir",
        type=Path,
        default=None,
        help="Override active-house-view dir (default: $PARALLAX_HOUSE_VIEW_DIR or ~/.parallax/active-house-view/).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit JSON instead of banner text.",
    )
    parser.add_argument(
        "--exit-code-by-state",
        action="store_true",
        help="Exit nonzero on expired/malformed (for shell gates).",
    )
    args = parser.parse_args(argv)

    view_dir = _resolve_dir(args.dir)
    status, integrity = checked_status(view_dir)

    if args.json:
        payload = {**status.to_dict(), "view_dir": str(view_dir), "integrity": integrity}
        print(json.dumps(payload, indent=2, sort_keys=True, default=str))
    else:
        print(status.banner)

    if args.exit_code_by_state:
        if status.state in {"expired", "malformed"}:
            return 2
        if status.state in {"not_yet_effective"}:
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
