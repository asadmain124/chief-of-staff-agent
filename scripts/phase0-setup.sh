#!/usr/bin/env bash
# Phase 0: install Hermes with one profile per role, read + draft only.
# Run on your own machine. Usage: scripts/phase0-setup.sh accelerate-ai-ceo personal
set -euo pipefail
[ "$#" -ge 1 ] || { echo "usage: $0 <role-id> [<role-id> ...]"; exit 2; }
: "${GOOGLE_OAUTH_CLIENT_ID:?export it from your keychain first (see docs/phase0-runbook.md)}"
: "${GOOGLE_OAUTH_CLIENT_SECRET:?export it from your keychain first (see docs/phase0-runbook.md)}"

command -v hermes >/dev/null || pip install "hermes-agent==0.19.0"
command -v uvx >/dev/null || { echo "install uv first: https://docs.astral.sh/uv/"; exit 1; }

cos validate
cos hermes-profiles --direct --out build/hermes-profiles --only "$@"
for role in "$@"; do
  hermes profile list | grep -qw "$role" || hermes profile create "$role"
  dest="$HOME/.hermes/profiles/$role"
  cp "build/hermes-profiles/$role/config.yaml" "$dest/config.yaml"
  cp "build/hermes-profiles/$role/SOUL.md" "$dest/SOUL.md"
  mkdir -p "$HOME/.chief-of-staff/credentials/$role"
  chmod 700 "$HOME/.chief-of-staff/credentials/$role"
  echo "ready: $role  ->  run:  $role chat"
done
