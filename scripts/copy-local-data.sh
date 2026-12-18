#!/bin/sh
# Copy this computer's .data/ to AWS, once, after the first deploy.
set -eu
cd "$(dirname "$0")/.."
export AWS_REGION="${AWS_REGION:-us-east-1}" AWS_DEFAULT_REGION="${AWS_REGION:-us-east-1}"
output() {
  uvx --from awscli aws cloudformation describe-stacks --stack-name social-calendar \
    --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text
}
uv run --no-project --python 3.13 --with boto3 python scripts/copy_local_data.py \
  "$(output EventsTable)" "$(output FlagsTable)" /social-calendar
