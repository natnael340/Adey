#!/usr/bin/env bash
# Publishes the built widget to the two files every customer's embed snippet loads.
#
#   widget/release.sh            publish dist/ as the version in package.json; does nothing if it is already out
#   widget/release.sh 1.0.0      put an already published version back (rollback)
set -euo pipefail
cd "$(dirname "$0")"

bucket=app.adeychatbot
prefix=static/chatbots
BUCKET=s3://$bucket/$prefix
PUBLIC=https://s3.us-east-2.amazonaws.com/app.adeychatbot/static/chatbots

die() { echo "release: $*" >&2; exit 1; }

put_once() {
  aws s3api put-object --bucket "$bucket" --key "$prefix/$version/$1" --if-none-match '*' \
    --body "$2" --content-type "$3" --cache-control "$4"
}

archive() {
  # An interrupted upload can resume only with identical bytes.
  put_once "$1" "dist/$1" "$2" "public, max-age=31536000, immutable" ||
    curl -sf "$PUBLIC/$version/$1" | cmp - "dist/$1" ||
    die "cannot store $version/$1, bump the version if the build changed"
}

verify() { # what customers download is what we uploaded
  curl -sf "$2/index.css" | cmp - "$1/index.css" && curl -sf "$2/index.js" | cmp - "$1/index.js"
}

go_live() {
  aws s3 cp "$1/index.css" "$BUCKET/index.css" --content-type text/css --cache-control "public, max-age=300"
  aws s3 cp "$1/index.js" "$BUCKET/index.js" --content-type text/javascript --cache-control "public, max-age=300"
  verify "$1" "$PUBLIC" || die "the live files do not match the upload, check them now"
}

if [ $# -gt 0 ]; then
  dir=$(mktemp -d)
  trap 'rm -rf "$dir"' EXIT
  curl -sf "$PUBLIC/$1/index.css" -o "$dir/index.css" && curl -sf "$PUBLIC/$1/index.js" -o "$dir/index.js" ||
    die "version $1 was never published"
  go_live "$dir"
  echo "release: $1 is live again"
  exit
fi

version=$(node -p 'require("./package.json").version')
case $(curl -s -o /dev/null -w '%{http_code}' "$PUBLIC/$version/released") in
  200) echo "release: $version is already published, bump the version in package.json to release"; exit ;;
  403 | 404) ;; # S3 answers 403 for a missing file when listing is not allowed
  *) die "cannot reach $PUBLIC" ;;
esac

archive index.css text/css
archive index.js text/javascript
verify dist "$PUBLIC/$version" || die "$version is not publicly readable, the live widget was not touched"
# Reserve the version before touching live files so a later deploy cannot undo a rollback.
put_once released package.json application/json no-cache
go_live dist
echo "release: $version is live"
