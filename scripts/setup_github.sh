#!/bin/sh
# Run once, from this computer, after ./scripts/deploy.sh: makes the AWS role
# that .github/workflows/test.yml uses to publish pushes to main.
# Safe to rerun. The repository's numbers are its and its owner's permanent
# GitHub IDs, so nobody could take over the name and use the role.
set -eu
cd "$(dirname "$0")/.."
export AWS_DEFAULT_REGION="${AWS_REGION:-us-east-1}"
SUBJECT="repo:nsaronson@12642983/event-calendar@1503776659:ref:refs/heads/main"
STACK=social-calendar-github DEPLOYED=/social-calendar/deployed
AWS="uvx --quiet --from awscli aws"
value() { $AWS ssm get-parameter --name $DEPLOYED --query Parameter.Value --output text |
  python3 -c "import json,sys; print(json.load(sys.stdin)['$1'])"; }
$AWS cloudformation deploy --template-file scripts/github-role.yaml --stack-name $STACK \
  --capabilities CAPABILITY_IAM --no-fail-on-empty-changeset --parameter-overrides \
  "Subject=$SUBJECT" "ApiFunction=$(value api)" "SyncFunction=$(value sync)" "SiteBucket=$(value bucket)" \
  "DistributionId=$(value distribution)" "DeployedParameter=$DEPLOYED"
echo "Add this on GitHub as a repository secret named AWS_ROLE_ARN:"
$AWS cloudformation describe-stacks --stack-name $STACK --query "Stacks[0].Outputs[0].OutputValue" --output text
