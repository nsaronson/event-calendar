#!/bin/sh
# ./run.sh preview [source...]   show what would be published
# ./run.sh sync                  publish to Google Calendar from this computer
# ./run.sh test                  run the tests
cd "$(dirname "$0")" || exit 1
PY="uv run --no-project --python 3.13 --with tzdata python"
if [ "$1" = test ]; then exec $PY -m unittest discover -s tests -t . ; fi
exec $PY -m social_calendar.main "$@"
