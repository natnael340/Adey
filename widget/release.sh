#!/usr/bin/env bash
# Publishes the built widget to the two files every customer's embed snippet loads.
#
#   widget/release.sh            publish dist/ as the version in package.json; does nothing if it is already out
#   widget/release.sh 1.0.0      put an already published version back (rollback)
set -euo pipefail
cd "$(dirname "$0")"

BUCKET=s3://app.adeychatbot/static/chatbots
PUBLIC=https://s3.us-east-2.amazonaws.com/app.adeychatbot/static/chatbots

die() { echo "release: $*" >&2; exit 1; }

upload() { # upload <dir> <S3 prefix> <cache-control>
  aws s3 cp "$1/index.css" "$2/index.css" --content-type text/css --cache-control "$3"
  aws s3 cp "$1/index.js" "$2/index.js" --content-type text/javascript --cache-control "$3"
}

verify() { # what customers download is what we uploaded
  curl -sf "$2/index.css" | cmp - "$1/index.css" && curl -sf "$2/index.js" | cmp - "$1/index.js"
}

go_live() {
  upload "$1" "$BUCKET" "public, max-age=300"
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

upload dist "$BUCKET/$version" "public, max-age=31536000, immutable"
verify dist "$PUBLIC/$version" || die "$version is not publicly readable, the live widget was not touched"
go_live dist
# last, so a release that failed half way runs again
aws s3 cp package.json "$BUCKET/$version/released" --content-type application/json
echo "release: $version is live"
