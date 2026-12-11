#!/usr/bin/env bash
# Deploy the all-in-one DevPilot AI demo to a Hugging Face Docker Space.
# Note: Hugging Face requires a PRO subscription to host Docker Spaces.
#
# Usage:  HF_TOKEN=hf_xxx scripts/deploy_huggingface.sh [owner/space-name] [git-ref]
#   owner/space-name  defaults to <your HF username>/devpilot-ai
#   git-ref           defaults to HEAD (only committed files are deployed)
#
# HF_TOKEN needs "write" access. Without it, git and curl must already be authenticated
# to huggingface.co (e.g. through a credential helper).
set -euo pipefail

REF="${2:-HEAD}"
ROOT="$(git rev-parse --show-toplevel)"
cd "$ROOT"

auth_args=()
git_auth=()
if [ -n "${HF_TOKEN:-}" ]; then
    auth_args=(-H "Authorization: Bearer ${HF_TOKEN}")
    git_auth=(-c "http.extraHeader=Authorization: Bearer ${HF_TOKEN}")
fi

if [ -n "${1:-}" ]; then
    SPACE="$1"
else
    owner="$(curl -fsS "${auth_args[@]}" https://huggingface.co/api/whoami-v2 | python3 -c 'import json,sys; print(json.load(sys.stdin)["name"])')"
    SPACE="${owner}/devpilot-ai"
fi
echo "Deploying ${REF} ($(git rev-parse --short "${REF}")) to https://huggingface.co/spaces/${SPACE}"

# Create the Space if it doesn't exist yet (409 = already exists).
status="$(curl -sS -o /dev/null -w '%{http_code}' "${auth_args[@]}" -H 'Content-Type: application/json' \
    -X POST https://huggingface.co/api/repos/create \
    -d "{\"type\":\"space\",\"name\":\"${SPACE#*/}\",\"organization\":\"${SPACE%%/*}\",\"sdk\":\"docker\",\"private\":false}")"
case "$status" in
    200|201) echo "Created Space ${SPACE}" ;;
    409) echo "Space ${SPACE} already exists" ;;
    *) echo "Could not create Space (HTTP ${status})" >&2; exit 1 ;;
esac

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT

# Only committed files, and only what the demo image needs.
git archive --format=tar "${REF}" backend sample-api frontend sample-data deploy/demo | tar -x -C "$STAGE"
rm -rf "$STAGE/backend/tests" "$STAGE/sample-api/tests"
mv "$STAGE/deploy/demo/Dockerfile" "$STAGE/Dockerfile"
mv "$STAGE/deploy/demo/SPACE_README.md" "$STAGE/README.md"
mv "$STAGE/deploy/demo/dockerignore" "$STAGE/.dockerignore"
# The Space image copies files from deploy/demo/ (kept in place).

name="$(git config user.name || echo 'DevPilot AI deploy')"
email="$(git config user.email || echo 'deploy@localhost')"
sha="$(git rev-parse --short "${REF}")"
(
    cd "$STAGE"
    git init -q -b main
    git add -A
    git -c user.name="$name" -c user.email="$email" commit -q -m "Deploy DevPilot AI ${sha}"
    git "${git_auth[@]}" push -q --force "https://huggingface.co/spaces/${SPACE}" main
)

echo "Pushed. The Space builds in a few minutes: https://huggingface.co/spaces/${SPACE}"
echo "Live app: https://${SPACE%%/*}-${SPACE#*/}.hf.space"
