"""One definition of a `{{ variable }}`, shared by extraction and rendering."""
import re
from typing import Iterable, List

_VARIABLE = re.compile(r"\{\{\s*(\w(?:[\w .-]*\w)?)\s*\}\}")


def extract_variables(*contents: str | None) -> List[str]:
    matches: List[str] = []
    for content in contents:
        if content:
            matches.extend(_VARIABLE.findall(content))
    return list(dict.fromkeys(matches))


def fill_template(template: str, variables: dict) -> str:
    """Substitute in a single pass, so a substituted value is never expanded again."""

    def replace(match: re.Match) -> str:
        name = match.group(1)
        if name not in variables:
            return match.group(0)
        value = variables[name]
        return "" if value is None else str(value)

    return _VARIABLE.sub(replace, template)


def missing_variables(required: Iterable[str], available: Iterable[str]) -> List[str]:
    known = set(available)
    return [name for name in required if name not in known]
