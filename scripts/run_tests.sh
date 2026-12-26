#!/bin/bash
# Runs the tests. No model is called and nothing under data/ is touched. Extra arguments go to pytest.
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 1
exec .venv/bin/python -B -m pytest tests "$@"
