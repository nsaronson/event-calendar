#!/bin/sh
# Publish the code and the site's files to what's already set up on AWS.
# GitHub runs this for every push to main; scripts/deploy.sh ends with it too.
# It never touches the database, and stops if template.yaml has changed, since
# that needs scripts/deploy.sh.
set -eu
cd "$(dirname "$0")/.."
export AWS_DEFAULT_REGION="${AWS_REGION:-us-east-1}" AWS_PAGER=""
[ -n "${AWS_CLI:-}" ] || AWS_CLI="uvx --quiet --from awscli aws"
INFO=$($AWS_CLI ssm get-parameter --name /social-calendar/deployed --query Parameter.Value --output text)
value() { printf %s "$INFO" | python3 -c "import json,sys; print(json.load(sys.stdin)['$1'])"; }
if [ "$(value template)" != "$(shasum -a 256 template.yaml | cut -c1-64)" ]; then
  echo "template.yaml has changed since the last full deploy, so nothing was published."
  echo "Run ./scripts/deploy.sh on your computer (see README)."
  exit 1
fi

rm -rf build && mkdir -p build/code
cp -R social_calendar config.toml build/code/
find build -name __pycache__ -prune -exec rm -rf {} +
uv pip install --quiet --no-config --python 3.13 --target build/code tzdata
(cd build/code && python3 -m zipfile -c ../code.zip *)
for which in api sync; do
  # Its answer includes the function's settings, so it isn't printed.
  $AWS_CLI lambda update-function-code --function-name "$(value $which)" --zip-file fileb://build/code.zip >/dev/null
  $AWS_CLI lambda wait function-updated --function-name "$(value $which)"
done

# Stamp the page's links to style.css, search.js, picks.js, day.js and app.js with this version, so
# browsers fetch the new copies instead of using ones they kept.
cp -R site build/site && rm -f build/site/_*
VERSION=$(cat site/*.js site/*.css | shasum | cut -c1-10)
sed -i.bak "s/style\.css\"/style.css?v=$VERSION\"/; s/search\.js\"/search.js?v=$VERSION\"/; s/picks\.js\"/picks.js?v=$VERSION\"/; s/day\.js\"/day.js?v=$VERSION\"/; s/app\.js\"/app.js?v=$VERSION\"/" build/site/*.html
rm build/site/*.bak
$AWS_CLI s3 sync build/site/ "s3://$(value bucket)/" --delete --only-show-errors --cache-control "no-cache"
$AWS_CLI cloudfront create-invalidation --distribution-id "$(value distribution)" --paths "/*" >/dev/null

# Is it really up? The page is this version, and events load.
URL=$(value url)
for try in 1 2 3 4 5 6 7 8 9 10 11 12; do
  if curl -fsS --max-time 20 "$URL/" 2>/dev/null | grep -q "app.js?v=$VERSION" &&
     curl -fsS --max-time 30 "$URL/api/config" >/dev/null 2>&1 &&
     curl -fsS --max-time 30 "$URL/api/public/events?check=$VERSION" 2>/dev/null |
       python3 -c "import json,sys; sys.exit(not json.load(sys.stdin)['events'])" 2>/dev/null; then
    echo "Live: $URL"
    exit 0
  fi
  sleep 10
done
echo "Published, but the site didn't answer properly afterwards: check $URL"
exit 1
