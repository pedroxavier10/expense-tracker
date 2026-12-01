"""Application version, read from the installed package metadata.

`backend/pyproject.toml` is the single source of truth for the backend version.
Release process: see docs/RELEASING.md.
"""

from importlib.metadata import PackageNotFoundError, version

_DISTRIBUTION_NAME = "expense-tracker-api"
UNKNOWN_VERSION = "0.0.0+unknown"


def get_app_version() -> str:
    """Return the version declared in pyproject.toml.

    Falls back to `UNKNOWN_VERSION` when the package is not installed (e.g. the
    code is run straight from a checkout without `pip install -e .`).
    """
    try:
        return version(_DISTRIBUTION_NAME)
    except PackageNotFoundError:
        return UNKNOWN_VERSION
