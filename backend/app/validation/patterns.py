"""
DevPilot AI - Build a string that matches a regular expression.

Lets the offline generator send valid values for fields such as phone numbers or SKUs. Covers
what contracts normally use (literals, classes, ranges, groups, alternation, repeats). Callers
must still check the result: look-arounds and back-references are not handled.
"""

import re._constants as sre
import re._parser as sre_parse
from typing import Any, List, Optional

from .schema_check import MAX_PATTERN_LENGTH, matches_pattern

_MAX_REPEAT = 64
_MAX_LENGTH = 512
_PRINTABLE = [chr(c) for c in range(33, 127)]


def pattern_sample(pattern: Any, last: bool = False) -> Optional[str]:
    """A string matching `pattern`, or None. `last` picks the last option of each character
    class and alternation, which gives a second, different sample."""
    if not isinstance(pattern, str) or len(pattern) > MAX_PATTERN_LENGTH:
        return None
    try:
        text = _build(sre_parse.parse(pattern), last, 0)
    except (re_error, ValueError, OverflowError, RecursionError):
        return None
    return text if len(text) <= _MAX_LENGTH and matches_pattern(text, pattern) else None


re_error = sre_parse.error


def _build(tokens: Any, last: bool, depth: int) -> str:
    if depth > 20:
        raise ValueError("pattern is nested too deeply")
    out: List[str] = []
    for op, arg in tokens:
        if op is sre.LITERAL:
            out.append(chr(arg))
        elif op is sre.ANY:
            out.append("z" if last else "a")
        elif op is sre.IN:
            out.append(_pick(arg, last))
        elif op is sre.NOT_LITERAL:
            out.append("b" if chr(arg) == "a" else "a")
        elif op is sre.CATEGORY:
            out.append(_category(arg, last))
        elif op in (sre.MAX_REPEAT, sre.MIN_REPEAT, sre.POSSESSIVE_REPEAT):
            low, high, item = arg
            count = max(low, 1) if high >= 1 else 0
            if count > _MAX_REPEAT:
                raise ValueError("pattern repeats too often")
            out.append(_build(item, last, depth + 1) * count)
        elif op is sre.SUBPATTERN:
            out.append(_build(arg[3], last, depth + 1))
        elif op is sre.BRANCH:
            out.append(_build(arg[1][-1 if last else 0], last, depth + 1))
        elif op is sre.AT:
            continue
        else:
            raise ValueError(f"unsupported pattern element: {op}")
        if sum(map(len, out)) > _MAX_LENGTH:
            raise ValueError("pattern is too long")
    return "".join(out)


def _pick(options: Any, last: bool) -> str:
    if options and options[0][0] is sre.NEGATE:
        banned = options[1:]
        allowed = [c for c in _PRINTABLE if not any(_covers(o, c) for o in banned)]
        if not allowed:
            raise ValueError("empty character class")
        return allowed[-1 if last else 0]
    op, arg = options[-1 if last else 0]
    if op is sre.LITERAL:
        return chr(arg)
    if op is sre.RANGE:
        return chr(arg[1] if last else arg[0])
    if op is sre.CATEGORY:
        return _category(arg, last)
    raise ValueError("unsupported character class")


def _covers(option: Any, char: str) -> bool:
    op, arg = option
    if op is sre.LITERAL:
        return ord(char) == arg
    if op is sre.RANGE:
        return arg[0] <= ord(char) <= arg[1]
    if op is sre.CATEGORY:
        return {sre.CATEGORY_DIGIT: char.isdigit(), sre.CATEGORY_WORD: char.isalnum() or char == "_",
                sre.CATEGORY_SPACE: char.isspace()}.get(arg, True)
    return True


def _category(category: Any, last: bool) -> str:
    return {
        sre.CATEGORY_DIGIT: "9" if last else "1",
        sre.CATEGORY_WORD: "z" if last else "a",
        sre.CATEGORY_SPACE: " ",
        sre.CATEGORY_NOT_DIGIT: "a",
        sre.CATEGORY_NOT_WORD: "-",
        sre.CATEGORY_NOT_SPACE: "a",
    }[category]
