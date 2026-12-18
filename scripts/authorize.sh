#!/bin/sh
exec uv run --no-project --python 3.13 python "$(dirname "$0")/authorize.py" "$@"
