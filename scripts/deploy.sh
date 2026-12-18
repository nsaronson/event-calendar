#!/bin/sh
# Usage: ALERT_EMAIL=you@example.com ./scripts/deploy.sh
# Safe to rerun; do so after every config.toml change.
set -eu
cd "$(dirname "$0")/.."
: "${ALERT_EMAIL:?Set ALERT_EMAIL to the address that should get failure alerts}"
export AWS_REGION="${AWS_REGION:-us-east-1}" AWS_DEFAULT_REGION="${AWS_REGION:-us-east-1}"
PREFIX=/social-calendar

./run.sh test
rm -rf build && mkdir build
cp -R social_calendar config.toml build/
find build -name __pycache__ -prune -exec rm -rf {} +
uv pip install --quiet --no-config --python 3.13 --target build tzdata

uv run --no-project --python 3.13 --with boto3 python scripts/push_secrets.py "$PREFIX"
uvx --from aws-sam-cli sam deploy \
  --template-file template.yaml --stack-name social-calendar \
  --resolve-s3 --capabilities CAPABILITY_IAM --no-fail-on-empty-changeset \
  --parameter-overrides "AlertEmail=$ALERT_EMAIL" "SsmPrefix=$PREFIX"
