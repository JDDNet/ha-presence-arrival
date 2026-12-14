#!/usr/bin/env bash
# Builds the test environment (.venv) from uv.lock. Needs the network, so the
# agent loop runs it outside the sandbox before each agent; run it yourself
# after cloning or after a dependency change.
set -euo pipefail
cd "$(dirname "$0")/.."
uv sync --locked
