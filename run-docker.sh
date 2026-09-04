#!/usr/bin/env sh
set -eu

PROJECT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
ENV_FILE="$PROJECT_DIR/.env"
IMAGE="${INKNOWLEDGE_MCP_IMAGE:-ghcr.io/sayamstasi/inknowledge-mcp:latest}"

command -v docker >/dev/null 2>&1 || {
  echo "Docker CLI is not installed." >&2
  exit 1
}
[ -f "$ENV_FILE" ] || {
  echo "Missing .env. Run ./install.sh first." >&2
  exit 1
}

mkdir -p "$PROJECT_DIR/downloads" "$PROJECT_DIR/uploads" "$PROJECT_DIR/templates"

exec docker run --rm -i --init \
  --env-file "$ENV_FILE" \
  --read-only \
  --tmpfs /tmp:rw,noexec,nosuid,size=64m \
  --cap-drop ALL \
  --security-opt no-new-privileges \
  --user "$(id -u):$(id -g)" \
  --volume "$PROJECT_DIR/downloads:/app/downloads" \
  --volume "$PROJECT_DIR/uploads:/data/uploads:ro" \
  --volume "$PROJECT_DIR/templates:/app/templates:ro" \
  --env INKNOWLEDGE_DOWNLOAD_DIR=/app/downloads \
  --env INKNOWLEDGE_UPLOAD_ROOTS=/data/uploads \
  --env INKNOWLEDGE_TEMPLATE_ROOTS=/app/templates \
  "$IMAGE"
