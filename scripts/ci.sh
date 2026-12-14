#!/usr/bin/env bash
# The offline checks: lint, format and the tests, from the environment
# scripts/setup.sh built. No network. Extra arguments go to pytest.
set -euo pipefail
cd "$(dirname "$0")/.."
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/python -m pytest "$@"
