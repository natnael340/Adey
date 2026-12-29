// @vitest-environment node
import { execFileSync } from "node:child_process";
import { chmodSync, cpSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, expect, test } from "vitest";

// A folder stands in for the bucket. `private` makes uploads unreadable, like a bucket that needs an ACL.
const AWS = `#!/bin/bash
if [ "$2" = put-object ]; then
  shift 2
  while [ $# -gt 0 ]; do
    case "$1" in
      --key) dest="$FAKE_S3/\${2#static/chatbots/}";;
      --body) src=$2;;
      --if-none-match) condition=$2;;
    esac
    shift 2
  done
  if [ "$condition" = '*' ] && [ -f "$dest" ]; then exit 1; fi
else
  dest="$FAKE_S3/\${4#s3://app.adeychatbot/static/chatbots/}"
  src=$3
fi
if [[ "$dest" == */released && -e "$FAKE_S3/fail-marker" ]]; then exit 1; fi
mkdir -p "$(dirname "$dest")" && cp "$src" "$dest"
`;
const CURL = `#!/bin/bash
out=; code=
while [ $# -gt 0 ]; do case $1 in -o) out=$2; shift;; -w) code=1; shift;; http*) url=$1;; esac; shift; done
file="$FAKE_S3/\${url#https://s3.us-east-2.amazonaws.com/app.adeychatbot/static/chatbots/}"
if [ "$file" = "$FAKE_S3/index.js" ] && [ -e "$FAKE_S3/fail-live" ]; then exit 22; fi
if [ -f "$file" ] && [ ! -e "$FAKE_S3/private" ]; then
  if [ -z "$out" ]; then cat "$file"; else cat "$file" > "$out"; fi
  [ -z "$code" ] || printf 200
else [ -z "$code" ] && exit 22; printf 403; fi
`;

let dir: string;
const s3 = (path: string) => join(dir, "s3", path);
const live = () => readFileSync(s3("index.js"), "utf8");

function build(version: string, js: string) {
  writeFileSync(join(dir, "package.json"), JSON.stringify({ version }));
  writeFileSync(join(dir, "dist/index.js"), js);
  writeFileSync(join(dir, "dist/index.css"), "css");
}

const release = (...args: string[]) =>
  execFileSync(join(dir, "release.sh"), args, {
    env: { ...process.env, PATH: `${join(dir, "bin")}:${process.env.PATH}`, FAKE_S3: join(dir, "s3") },
    encoding: "utf8",
    stdio: "pipe",
  });

beforeEach(() => {
  dir = mkdtempSync(join(tmpdir(), "adey-release-"));
  for (const name of ["s3", "bin", "dist"]) mkdirSync(join(dir, name));
  cpSync(join(__dirname, "../release.sh"), join(dir, "release.sh"));
  for (const [name, script] of [["aws", AWS], ["curl", CURL]]) {
    writeFileSync(join(dir, "bin", name), script);
    chmodSync(join(dir, "bin", name), 0o755);
  }
  writeFileSync(s3("index.js"), "old widget");
});
afterEach(() => rmSync(dir, { recursive: true }));

test("a new version replaces the live file, and can be rolled back", () => {
  build("1.0.0", "one");
  release();
  build("1.1.0", "two");
  release();
  expect(live()).toBe("two");

  release("1.0.0");
  expect(live()).toBe("one");
  release(); // the next deploy must not undo the rollback
  expect(live()).toBe("one");
});

test("a published version is never overwritten", () => {
  build("1.0.0", "one");
  release();
  build("1.0.0", "changed without a new version");
  expect(release()).toContain("already published");
  expect(live()).toBe("one");
});

test("the live widget is not touched when the upload is not public", () => {
  writeFileSync(s3("private"), "");
  build("1.0.0", "one");
  expect(() => release()).toThrow(/not publicly readable/);
  expect(live()).toBe("old widget");
  expect(existsSync(s3("1.0.0/released"))).toBe(false);
});

test("rolling back to an unknown version changes nothing", () => {
  expect(() => release("9.9.9")).toThrow(/never published/);
  expect(live()).toBe("old widget");
});

test("a failed live check cannot undo a later rollback on the next deploy", () => {
  build("1.0.0", "one");
  release();
  build("1.1.0", "two");
  writeFileSync(s3("fail-live"), "");
  expect(() => release()).toThrow(/live files/);
  expect(live()).toBe("two");
  rmSync(s3("fail-live"));
  release("1.0.0");
  release();
  expect(live()).toBe("one");
});

test.each(["index.css", "index.js"])("never overwrites immutable %s after an interrupted release", (file) => {
  build("1.0.0", "one");
  mkdirSync(s3("1.0.0"));
  const path = s3("1.0.0/" + file);
  writeFileSync(path, "original");
  expect(() => release()).toThrow();
  expect(readFileSync(path, "utf8")).toBe("original");
  expect(live()).toBe("old widget");
});

test("a failed marker write leaves live files alone and allows an identical retry", () => {
  build("1.0.0", "one");
  writeFileSync(s3("fail-marker"), "");
  expect(() => release()).toThrow();
  expect(live()).toBe("old widget");
  rmSync(s3("fail-marker"));
  release();
  expect(live()).toBe("one");
});
