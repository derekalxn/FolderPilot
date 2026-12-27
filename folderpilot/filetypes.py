"""Limit a plan to one or more file types: a category such as Images, or an extension such as .pdf."""
from pathlib import Path

from .organization import CATEGORIES, classify

NAMES = (*CATEGORIES, 'Other')


def normalize_types(types):
    """Validate a selection. An empty selection means every file."""
    result = []
    for value in types:
        value = value.strip()
        category = next((name for name in NAMES if name.casefold() == value.casefold()), None)
        if category:
            result.append(category)
        elif value.startswith('.') and value[1:].isalnum():
            result.append(value.lower())
        else:
            raise ValueError(f'Unknown file type: {value}. Use a category such as Images or an extension such as .pdf.')
    return tuple(dict.fromkeys(result))


def matches(name, types):
    return not types or classify(name) in types or Path(name).suffix.lower() in types
