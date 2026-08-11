# Public check: format, lint, types, tests with full script coverage.
check:
    ruff format --check .
    ruff check .
    mypy
    pytest

fmt:
    ruff format .
    ruff check --fix .
