"""Read what a portfolio report says about each holding, so repeated runs can be compared.

Reads the report's own tables by column name. A value that cannot be found is left out, and
the grader reports it as UNREAD: two reports that both failed to parse do not agree.
"""
from __future__ import annotations

import re

from tier1_structural import _section_text

# A holding symbol, such as ZQAC.O. "U.S" and "U.K" are not.
_SYMBOL = re.compile(r"\b(?!U\.[SK]\b)[A-Z0-9]{1,6}[a-z]?\.[A-Z]{1,2}\b")
_FLAGS = ("Low Score", "Value Trap", "Concentration", "Redundancy", "Macro Misalignment",
          "View Misalignment", "View Excluded")
_BADGE = re.compile(r"\b(Healthy|HEALTHY|Monitor|MONITOR|Attention|ATTENTION)\b")
_FLAG_NAME = re.compile("|".join(_FLAGS), re.I)
_NEGATED = re.compile(
    r"\b(?:can)?not (?:be )?(?:fully )?(?:checked|scored|run|evaluated|assessed|flagged|triggered|tripped|raised)\b"
    rf"|\b(?:did|does|do) not\b|\bskipped\b|\bnot? (?:health )?(?:flags?|{_FLAG_NAME.pattern})\b"
    rf"|(?:{_FLAG_NAME.pattern})\W{{1,3}}none\b(?! other\))|\b(?:no (?:other )?holdings?|none of)\b(?=.*(?:{_FLAG_NAME.pattern}))", re.I)
_LINKING = re.compile(r"\b(?:and|or|could|can|was|were|is|are|has|have|been|checks?)\b|[\s:,*/&]", re.I)
_FIGURE = re.compile(r"\([\d.%≤≥<>=]*\)|[\d.%≤≥<>=]")
_CLAUSE_END = re.compile(r"[;.]\s|\bbut\b")
# Status words: recommendation-matrix.md "Statuses", then rebalance's SKILL.md, Batch C item 4.
_STATUSES = ("flagged for full-position review", "flagged for partial-position review", "flagged for allocation review",
             "flagged for further review", "not fully checked", "no threshold breach",
             "outside your limit", "differs from your house view", "flagged for review",
             "your house view leans against it", "no flag")
_REVIEW = re.compile(r"\b(?:full|partial)[ -]position\b|\ballocation\b|\bfurther\b")
_UNCHECKED = re.compile(r"not checked\b", re.I)
# What a flag column may hold that is a limit, a note or a count of none, and not a flag.
_NOT_A_FLAG = re.compile(r"(?:.*\b)?(?:outside your limit|prohibited|view leans against)\b.*|0(?: flags?)?|nil", re.I)
# "Does not match the outlook" may give the reason for a flag. "Does not apply" denies one.
_REASON = re.compile(r"\b(?:did|does|do) not\b(?! apply\b)", re.I)
_NONE_FLAGGED = re.compile(r"\bno (?:(?:health )?flags?|holdings? (?:trip|trigger)(?:s|ped|ed)?)\b", re.I)
_FLAG_COLUMN = re.compile(r"\bflags?(?:\(s\)| (?:triggered|tripped|raised))?$")
_BLANK = re.compile(r"[-\u2013\u2014\u2717\u2718\u274c]?|(?:no|none|n/?a|clear)\b.*", re.I)


def _tables(text: str) -> list[list[dict[str, str]]]:
    """Every markdown table in `text`, as rows keyed by lower-case column name."""
    tables: list[list[dict[str, str]]] = []
    header: list[str] | None = None
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("|"):
            header = None
            continue
        cells = [c.strip().strip("*").strip() for c in line.strip("|").split("|")]
        if header is None:
            header = [c.lower() for c in cells]
            tables.append([])
        elif not all(re.fullmatch(r":?-+:?", c) for c in cells):
            tables[-1].append(dict(zip(header, cells)))
    return tables


def _names_a_flag(text: str) -> bool:
    return any(f.lower() in text.lower() for f in _FLAGS)


def _may_state_a_flag(before: str, negation: str, after: str) -> bool:
    """Whether a clause may state a flag as well as its negation. When in doubt, yes.

    "Low Score, Value Trap not checked" may state the first flag, and "Not scored this week, Low Score" the
    last. "Macro Misalignment: the outlook does not favor Materials" gives a reason for its flag. A denial
    stays on its own side of a bracket, so "Redundancy (Value Trap not flagged)" may state the first flag.
    "Value Trap: not checked", "Low Score (7.4) not flagged" and "Not checked: Low Score, Value Trap" state none.
    """
    # Words between a flag and the negation mean the negation may be about something else. So does a
    # figure, unless the flag itself is what is denied.
    _, *rest = _FLAG_NAME.split(re.sub(r"\s*[-\u2013\u2014]\s*$", "", before))
    between = [_LINKING.sub("", part) for part in rest]
    if re.search("flagged|triggered", negation, re.I):
        between = [_FIGURE.sub("", part) for part in between]
    if (re.fullmatch(r"no (?:health )?flags?", negation, re.I) or _names_a_flag(before)) and any(
            _names_a_flag(part) and not _NEGATED.search(part) for part in re.split(r"[,()]", after)):
        return True   # "No health flags, View Misalignment", "Value Trap not flagged (Redundancy)"
    # Flags after a comma are part of a list when the text before the comma names one too.
    listed, _, last = after.partition(",")
    stated = any(_names_a_flag(part) and not _NEGATED.search(part) for part in last.split(","))
    new = stated and not _names_a_flag(listed) and not re.match(r"no (?!other |holding)", negation, re.I)
    return _names_a_flag(before.rpartition(",")[0]) or any(between) or new


def _named_flags(text: str) -> set[str]:
    """Flags a cell states, leaving out clauses that say a check did not run."""
    out: set[str] = set()
    for clause in _CLAUSE_END.split(text):
        named = {f for f in _FLAGS if f.lower() in clause.lower()}
        negated = _NEGATED.search(clause)
        if not negated:
            out |= named
        elif _may_state_a_flag(clause[:negated.start()], negated.group(), clause[negated.end():]):
            out.add(f"unclear: {clause.strip()}")
    return out


def _names_without_a_symbol(cell: str) -> bool:
    """Whether a list of holdings has an entry that is only a name, as in "ZQAC.O, Farrowgate Minerals"."""
    listed = re.sub(r"\([^()]*\)", lambda m: m.group() if _SYMBOL.search(m.group()) else "", cell)
    if _BLANK.fullmatch(cell) or _NEGATED.search(listed):
        return False
    return any(re.fullmatch(r"\s*[A-Z][A-Za-z&.' -]*", entry) and not _SYMBOL.search(entry)
               for entry in re.split(r"[,;/+]|\band\b|<br ?/?>", listed))


def _holding_column(row: dict[str, str]) -> str:
    """The column headed as the holding, or else the first one with a symbol in it."""
    headed = [c for c in row if re.search(r"\b(symbol|ticker|holding|ric)\b", c)]
    return next(iter(headed or [c for c in row if _SYMBOL.search(row[c])] or row), "")


def _held_by_none(row: dict[str, str]) -> bool:
    """A flag's row that says none beside the flag or under the holdings: "| Low Score | 5.0 or below | None |"."""
    flag, *rest = [*row.values(), ""]
    held = [v for c, v in row.items() if re.search(r"\bholdings?\b", c, re.I)]
    return bool(_named_flags(flag)) and any(re.match(r"none\b", v, re.I) for v in [*held, *rest[:1]])


def _flags_by_holding(section: str) -> dict[str, set[str]] | None:
    """The flags that the section's tables give each holding.

    None when the section states a flag that no table row gives to its holding: that flag would otherwise
    read as "no flags". A flag stated without a symbol counts as one, because its holding is not known. So
    does a flag whose row denies something beside its holdings.
    """
    out: dict[str, set[str]] = {}
    for table in _tables(section):
        for row in table:
            key = _holding_column(row)
            cells = list(row.values())
            listed = next(filter(_SYMBOL.search, cells[1:]), "")
            if _named_flags(cells[0]) and cells[0] != row[key] and (
                    _names_without_a_symbol(row[key]) or _NEGATED.search(listed)):
                return None   # "ZQAC.O, ZQCE.L (ZQGS.L not checked)": which of them have the flag is not clear
            # "| ZQAC.O | Low Score | not checked: no score |" states no flag. "not checked: Value Trap"
            # in that place is about another check, so the flag beside it stands.
            items = [(k, "") if _named_flags(v) and _UNCHECKED.match(after) and not _names_a_flag(after) else (k, v)
                     for (k, v), after in zip(row.items(), [*cells[1:], ""])]
            row, cells = dict(items), [v for _, v in items]
            named = _SYMBOL.findall(row.get(key, ""))
            flags = _named_flags(cells[0])
            if flags and (not named or (cells[0] != row[key] and len(named) > 1)):
                # One flag per row, with several holdings.
                symbols = _SYMBOL.findall(" ".join(c for c in cells[1:] if not _NEGATED.search(c)))
                first = next((c for c in cells[1:] if c not in ("", "-", "\u2013", "\u2014", "0")), "")
                if not symbols and (_BLANK.fullmatch(first) or _NEGATED.search(first) or _held_by_none(row)):
                    continue   # "| Value Trap | None |"
            else:
                # Holdings first: flags in the cells, or one column per flag.
                symbols = named
                for column, cell in row.items():
                    if column == key:
                        continue
                    flags |= _named_flags(cell)
                    negated = _NEGATED.search(cell)
                    reason = _REASON.search(cell) and not _BLANK.fullmatch(cell)
                    if _FLAG_COLUMN.search(column) and not (_BLANK.fullmatch(cell) or _NOT_A_FLAG.fullmatch(cell)
                                                            or (negated and not reason) or _names_a_flag(cell)):
                        flags.add(f"unclear: {cell}")   # a flag under a name this reader does not know
                    if not _BLANK.fullmatch(cell) and not negated:
                        flags |= _named_flags(column)
                    elif negated and _names_a_flag(column) and (reason or (
                            re.search("checked|scored|run|did not", negated.group(), re.I)
                            and re.search(r"\d(?!\d* (?:day|week|month))", cell[:negated.start()]))):
                        flags.add(f"unclear: {column} {cell}")   # "4.1, not scored since" still gives a value
            if flags and not symbols:
                return None
            for symbol in symbols:
                out.setdefault(symbol, set()).update(flags)
    for line in section.splitlines():
        if line.strip().startswith("|"):
            continue
        for clause in filter(_named_flags, _CLAUSE_END.split(line.replace("vs. ", "vs "))):
            stated = {f for f in _FLAGS if f.lower() in clause.lower()}
            symbols = _SYMBOL.findall(clause)
            if not symbols or not all(stated <= out.get(s, set()) for s in symbols):
                return None
    return out


def _status(cell: str) -> str:
    """The published status a cell gives. A cell that denies one, or names a second, stays as written."""
    plain = re.sub(r"[*_`]", "", cell).replace("\u2011", "-").strip(" .")
    named = [s for s in _STATUSES if re.search(rf"\b{s}\b", plain)]
    if len(named) != 1 or ("review" in named[0] and any(r not in named[0] for r in _REVIEW.findall(plain))):
        return cell
    # "No flag, score not checked" is not a clean result, so "no flag" and "no threshold breach" must stand alone.
    if re.search(rf"\bno[tr]?\b.*{named[0]}", plain) or (named[0].startswith("no ") and plain != named[0]):
        return cell
    return named[0]


def holding_readings(transcript, spec, *, holdings_section: str, flags_section: str | None = None) -> dict:
    """{"health": badge, "house view": ..., "priority SYM": ..., "status SYM": ..., "flags SYM": (...)}."""
    prose = transcript.final_prose
    # The status helper's banner must be shown word for word, and the alignment table goes with it.
    aligned = _section_text(prose, "House View Alignment", spec.section_labels)
    out: dict = {"house view": "applied" if "Active house view: '" in prose and aligned else "not applied"}
    if badge := _BADGE.search(_section_text(prose, "Health Status", spec.section_labels)):
        out["health"] = badge.group(1).lower()
    symbols: list[str] = []
    for table in _tables(_section_text(prose, holdings_section, spec.section_labels)):
        for row in table:
            for symbol in _SYMBOL.findall(row.get(_holding_column(row), "")):
                symbols.append(symbol)
                for column in ("priority", "status"):
                    if row.get(column):
                        value = row[column].lower()
                        levels = set(re.findall(r"\b(?:high|medium|low)\b", _FLAG_NAME.sub("", value))) if column == "priority" else ()
                        value = levels.pop() if len(levels) == 1 else _status(value) if column == "status" else value
                        name = f"{column} {symbol}"
                        # A holding listed twice with two answers has given neither.
                        out[name] = value if out.get(name, value) == value else f"{out[name]} / {value}"
    if flags_section:
        # A summary bullet may start with the same words, so the heading comes first when there is one.
        heading = re.search(rf"^#+ +{re.escape(flags_section)}\b", prose, re.M | re.I)
        section = _section_text(prose[heading.start():] if heading else prose, flags_section, spec.section_labels)
        # A heading outside the known labels ends the section too. Its tables are not about flags.
        if level := re.match(r"#+(?= )", section):
            section = re.split(rf"\n(?=#{{1,{len(level[0])}}} )", section)[0]
        found = _flags_by_holding(section)
        # A flags section with no readable flag is a layout this reader does not know, unless it says there is none.
        rows = [row for table in _tables(section) for row in table]
        none = _NONE_FLAGGED.search(section) or (rows and all(map(_held_by_none, rows)))
        if found is not None and (any(found.values()) or none):
            for symbol in {*symbols, *found}:
                out[f"flags {symbol}"] = tuple(sorted(found.get(symbol, ())))
    return out
