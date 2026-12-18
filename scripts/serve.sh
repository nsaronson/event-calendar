#!/bin/sh
cd "$(dirname "$0")/.." && exec uv run --no-project --python 3.13 --with tzdata python scripts/serve.py
