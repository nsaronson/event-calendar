#!/bin/sh
# ./run.sh preview [source...]   show what would be saved
# ./run.sh sync                  collect and save (to .data/ on this computer)
# ./run.sh reminders             sources and reminders added on this computer's copy of the site
# ./run.sh reminders --live      the same from the hosted site (needs AWS credentials; only reads)
# ./run.sh test [name...]        run the tests, or only some (tests.sources.test_film)
cd "$(dirname "$0")" || exit 1
PY="uv run --no-project --python 3.13 --with tzdata python"
if [ "$1" = test ]; then shift; exec $PY -m tests "$@"; fi
if [ "$1 $2" = "reminders --live" ]; then PY="uv run --no-project --python 3.13 --with tzdata --with boto3 python"; fi
exec $PY -m social_calendar.main "$@"
