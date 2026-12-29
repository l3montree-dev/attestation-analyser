import re


def normalize_project_name(name: str) -> str:
    """PEP 503 name normalization."""
    # From https://peps.python.org/pep-0503/#normalized-names
    return re.sub(r"[-_.]+", "-", name).lower()
