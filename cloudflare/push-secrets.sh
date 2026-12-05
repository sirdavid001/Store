#!/usr/bin/env bash
# Copy the store's settings from a .env-style file (for example one written by
# `npx vercel env pull`) into this Worker as Cloudflare secrets. Run it yourself after
# `npx wrangler login`; it never prints the values.
#
#   ./push-secrets.sh path/to/production.env
#
# Only the names the app reads are sent (APP_ENV_NAMES in src/index.ts); Vercel's own VERCEL_*
# variables, DJANGO_DEBUG and anything else in the file are skipped.
set -euo pipefail

src="${1:-}"
if [[ -z "$src" || ! -f "$src" ]]; then
  echo "usage: $0 path/to/production.env" >&2
  exit 1
fi

cd "$(dirname "$0")"
allow=$(sed -n '/^const APP_ENV_NAMES = \[/,/\] as const;/p' src/index.ts | grep -oE '"[A-Z][A-Z0-9_]+"' | tr -d '"')

tmp="$(mktemp)"
trap 'rm -f "$tmp"' EXIT
python3 - "$src" "$tmp" $allow <<'PY'
import json, os, sys
src, out, *allow = sys.argv[1:]
allowed, values, skipped = set(allow), {}, []
for raw in open(src, encoding="utf-8"):
    line = raw.strip()
    if not line or line.startswith("#") or "=" not in line:
        continue
    name, value = line.split("=", 1)
    name = name.removeprefix("export ").strip()
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1]
    if name in allowed and value:
        values[name] = value
    else:
        skipped.append(name)
fd = os.open(out, os.O_WRONLY | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w", encoding="utf-8") as handle:
    json.dump(values, handle)
print(f"sending {len(values)} settings: {', '.join(sorted(values))}")
if skipped:
    print(f"skipping {len(skipped)}: {', '.join(sorted(skipped))}")
missing = [n for n in ("DATABASE_URL", "DJANGO_SECRET_KEY") if n not in values]
if missing:
    sys.exit(f"stopping: {', '.join(missing)} missing or empty in {src}")
PY

npx wrangler secret bulk "$tmp"
