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
_NEGATED = re.compile(
    r"\bnot (?:be )?(?:checked|scored|run|evaluated|flagged|triggered)\b|\b(?:did|does|do) not\b"
    r"|\bnot? (?:flags?|" + "|".join(_FLAGS) + r")\b", re.I)
_SENTENCE_END = re.compile(r"(?<!vs)\.\s")
_HEADING = re.compile(r"#+ .*|\*\*[^*]+\*\*:?")
_UNCHECKED = re.compile(r"not checked\b", re.I)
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


def _named_flags(text: str) -> set[str]:
    """Flags a cell states, leaving out clauses that say a check did not run."""
    out: set[str] = set()
    for clause in re.split(r"[;.]\s|\bbut\b", text):
        named = {f for f in _FLAGS if f.lower() in clause.lower()}
        negated = _NEGATED.search(clause)
        if not negated:
            out |= named
        elif any(f.lower() in clause[:negated.start()].lower().rpartition(",")[0] for f in named):
            # "Low Score, Value Trap not checked": the first may be a flag. Do not guess.
            out.add(f"unclear: {clause.strip()}")
    return out


def _holding_column(row: dict[str, str]) -> str:
    """The column headed as the holding, or else the first one with a symbol in it."""
    headed = [c for c in row if re.search(r"\b(symbol|ticker|holding|ric)\b", c)]
    return next(iter(headed or [c for c in row if _SYMBOL.search(row[c])] or row), "")


def _flags_by_holding(section: str) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    holding = ""
    for line in section.splitlines():   # findings on lines of their own, outside a table
        text = line.strip(" -*`#:")
        flags = _named_flags(_SENTENCE_END.split(text)[0])
        if line.strip().startswith("|") or not text:
            continue
        named = _SYMBOL.findall(text)
        heading = _HEADING.fullmatch(line.strip()) or _SYMBOL.fullmatch(re.sub(r"\s*\(.*?\)", "", text))
        if heading and not flags:   # "**ZQAC.O (18%)**": the flags on the lines below are this holding's
            holding = named[0] if len(named) == 1 else ""
        elif _SYMBOL.match(text):   # "- ZQAC.O: Low Score"
            holding = ""
            out.setdefault(named[0], set()).update(flags)
        elif flags and text.lower().startswith(tuple(f.lower() for f in _FLAGS)):
            for symbol in named or [holding] * bool(holding):   # "- Low Score: ZQAC.O"
                out.setdefault(symbol, set()).update(flags)
    for table in _tables(section):
        for row in table:
            key = _holding_column(row)
            # "| ZQAC.O | Low Score | not checked: no score |" states no flag. "not checked: Value Trap"
            # in that place is about another check, so the flag beside it stands.
            items = [(k, "") if _named_flags(v) and _UNCHECKED.match(after) and not _names_a_flag(after) else (k, v)
                     for (k, v), after in zip(row.items(), [*list(row.values())[1:], ""])]
            row, cells = dict(items), [v for _, v in items]
            named = _SYMBOL.findall(row.get(key, ""))
            flags = _named_flags(cells[0])
            if named and not (flags and cells[0] != row[key] and len(named) > 1):
                # Holdings first: flags in the cells, or one column per flag.
                for column, cell in row.items():
                    if column == key:
                        continue
                    flags |= _named_flags(cell)
                    if not _BLANK.fullmatch(cell) and not _NEGATED.search(cell):
                        flags |= _named_flags(column)
                for symbol in named:
                    out.setdefault(symbol, set()).update(flags)
            elif flags:   # one flag per row, with several holdings
                stated = " ".join(c for c in cells[1:] if not _NEGATED.search(c))
                for symbol in _SYMBOL.findall(stated):
                    out.setdefault(symbol, set()).update(flags)
    return out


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
                        value = re.sub(r"\s*\(.*?\)", "", row[column]).lower()
                        level = re.match(r"(high|medium|low)\b", value) if column == "priority" else None
                        out[f"{column} {symbol}"] = level.group() if level else value
    if flags_section:
        section = _section_text(prose, flags_section, spec.section_labels)
        found = _flags_by_holding(section)
        # A flags section with no readable flag is a layout this reader does not know.
        if any(found.values()) or re.search(r"\bno (?:health )?flags?\b", section, re.I):
            for symbol in {*symbols, *found}:
                out[f"flags {symbol}"] = tuple(sorted(found.get(symbol, ())))
    return out
