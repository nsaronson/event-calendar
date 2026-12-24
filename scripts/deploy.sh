#!/bin/sh
# Usage:
#   ALERT_EMAIL=you@example.com SIGNIN_EMAILS=you@gmail.com \
#   GOOGLE_CLIENT_ID=xxxx.apps.googleusercontent.com ./scripts/deploy.sh
# GOOGLE_CLIENT_ID can be left out on the very first deploy (see README).
# Safe to rerun. Pushing to main publishes changes to the code and the site by
# itself (scripts/release.sh, on GitHub); this is for changes to template.yaml
# or .secrets/, and for setting up.
# Anyone can sign in; SIGNIN_EMAILS is who can also get emails about changes.
set -eu
cd "$(dirname "$0")/.."
: "${ALERT_EMAIL:?Set ALERT_EMAIL to the address that should get failure alerts}"
: "${SIGNIN_EMAILS:?Set SIGNIN_EMAILS to the Google account(s) that can get change emails}"
export AWS_REGION="${AWS_REGION:-us-east-1}" AWS_DEFAULT_REGION="${AWS_REGION:-us-east-1}"
export SAM_CLI_TELEMETRY=0
# The site's domain, which must be in this account's Route 53. DOMAIN= for none.
DOMAIN="${DOMAIN-godosmth.com}"
# An earlier domain that still works, by redirecting. OLD_DOMAIN= for none.
OLD_DOMAIN="${OLD_DOMAIN-nathancalendar.com}"
PREFIX=/social-calendar
STACK=social-calendar
AWS="uvx --from awscli aws"

./run.sh test
rm -rf build && mkdir build
cp -R social_calendar config.toml build/
find build -name __pycache__ -prune -exec rm -rf {} +
uv pip install --quiet --no-config --python 3.13 --target build tzdata

uv run --no-project --python 3.13 --with boto3 python scripts/push_secrets.py "$PREFIX"

# Change emails go out through Amazon SES. Until SES lets this account email
# anyone, each address must be verified once (SES emails a link to click).
for address in $(echo "$ALERT_EMAIL,$SIGNIN_EMAILS" | tr ',' ' '); do
  state=$($AWS ses get-identity-verification-attributes --identities "$address" \
    --query "VerificationAttributes.\"$address\".VerificationStatus" --output text)
  if [ "$state" != "Success" ]; then
    $AWS ses verify-email-identity --email-address "$address"
    echo "Sent an SES verification email to $address (click the link in it)"
  fi
done
zone() {
  [ -n "$1" ] || return 0
  id=$($AWS route53 list-hosted-zones-by-name --dns-name "$1" \
    --query "HostedZones[?Name=='$1.' && !(Config.PrivateZone)].Id | [0]" --output text | sed 's#.*/##')
  [ "$id" != "None" ] || { echo "No Route 53 hosted zone for $1 in this account" >&2; return 1; }
  echo "$id"
}
ZONE=$(zone "$DOMAIN")
OLD_ZONE=$(zone "$OLD_DOMAIN")
uvx --from aws-sam-cli sam deploy \
  --template-file template.yaml --stack-name "$STACK" \
  --resolve-s3 --capabilities CAPABILITY_IAM --no-fail-on-empty-changeset \
  --parameter-overrides "AlertEmail=$ALERT_EMAIL" "SsmPrefix=$PREFIX" \
    "SignInEmails=$SIGNIN_EMAILS" "GoogleClientId=${GOOGLE_CLIENT_ID:-}" \
    "DomainName=$DOMAIN" "HostedZoneId=$ZONE" \
    "OldDomainName=$OLD_DOMAIN" "OldHostedZoneId=$OLD_ZONE"

output() {
  $AWS cloudformation describe-stacks --stack-name "$STACK" \
    --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text
}
resource() {
  $AWS cloudformation describe-stack-resource --stack-name "$STACK" --logical-resource-id "$1" \
    --query StackResourceDetail.PhysicalResourceId --output text
}
# What scripts/release.sh needs to know, there or on GitHub.
$AWS ssm put-parameter --name "$PREFIX/deployed" --type String --overwrite --value "$(printf \
  '{"template":"%s","api":"%s","sync":"%s","bucket":"%s","distribution":"%s","url":"%s"}' \
  "$(shasum -a 256 template.yaml | cut -c1-64)" "$(resource Api)" "$(resource Sync)" \
  "$(output SiteBucket)" "$(output DistributionId)" "$(output SiteUrl)")" >/dev/null
./scripts/release.sh
