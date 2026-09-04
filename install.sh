#!/usr/bin/env sh
set -eu

PROJECT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
ENV_FILE="$PROJECT_DIR/.env"
IMAGE="${INKNOWLEDGE_MCP_IMAGE:-ghcr.io/sayamstasi/inknowledge-mcp:latest}"
SERVER_NAME="${INKNOWLEDGE_MCP_SERVER_NAME:-inknowledge}"
BUILD_LOCAL="${INKNOWLEDGE_MCP_BUILD_LOCAL:-false}"
AUTH_MODE="${INKNOWLEDGE_MCP_AUTH_MODE:-oauth2_client_credentials}"

command -v docker >/dev/null 2>&1 || {
  echo "Docker is not installed." >&2
  exit 1
}
docker info >/dev/null

if [ ! -f "$ENV_FILE" ]; then
  printf 'InKnowledge URL [https://kb.modusbi.ru]: '
  read -r BASE_URL
  BASE_URL=${BASE_URL:-https://kb.modusbi.ru}
  CLIENT_ID=
  CLIENT_SECRET=
  USERNAME=
  PASSWORD=
  if [ "$AUTH_MODE" = "portal_session" ] || [ "$AUTH_MODE" = "basic" ]; then
    printf 'InKnowledge login or email: '
    read -r USERNAME
    [ -n "$USERNAME" ] || { echo "Username is required." >&2; exit 1; }
    printf 'InKnowledge password: '
    stty -echo
    read -r PASSWORD
    stty echo
    [ -n "$PASSWORD" ] || { echo "Password is required." >&2; exit 1; }
  elif [ "$AUTH_MODE" = "oauth2_client_credentials" ]; then
    printf 'OAuth client ID: '
    read -r CLIENT_ID
    [ -n "$CLIENT_ID" ] || { echo "Client ID is required." >&2; exit 1; }
    printf 'OAuth client secret: '
    stty -echo
    read -r CLIENT_SECRET
    stty echo
  else
    echo "INKNOWLEDGE_MCP_AUTH_MODE must be oauth2_client_credentials, portal_session, or basic." >&2
    exit 1
  fi
  printf '\nSite ID [20124]: '
  read -r SITE_ID
  SITE_ID=${SITE_ID:-20124}
  case "$BASE_URL$AUTH_MODE$CLIENT_ID$CLIENT_SECRET$USERNAME$PASSWORD$SITE_ID" in
    *"
"*) echo "Multiline values are not supported." >&2; exit 1 ;;
  esac
  umask 077
  {
    printf '%s\n' '# Local secrets for InKnowledge MCP. Never commit this file.'
    printf 'INKNOWLEDGE_BASE_URL=%s\n' "$BASE_URL"
    printf 'INKNOWLEDGE_AUTH_MODE=%s\n' "$AUTH_MODE"
    printf 'INKNOWLEDGE_CLIENT_ID=%s\n' "$CLIENT_ID"
    printf 'INKNOWLEDGE_CLIENT_SECRET=%s\n' "$CLIENT_SECRET"
    printf 'INKNOWLEDGE_USERNAME=%s\n' "$USERNAME"
    printf 'INKNOWLEDGE_PASSWORD=%s\n' "$PASSWORD"
    printf 'INKNOWLEDGE_GROUP_IDS=\n'
    printf 'INKNOWLEDGE_LANGUAGE_ID=ru_RU\n'
    printf 'INKNOWLEDGE_SITE_ID=%s\n' "$SITE_ID"
    printf 'INKNOWLEDGE_TIMEOUT_SECONDS=30\n'
    printf 'INKNOWLEDGE_VERIFY_SSL=true\n'
    printf 'INKNOWLEDGE_DOWNLOAD_DIR=/app/downloads\n'
    printf 'INKNOWLEDGE_MAX_DOWNLOAD_BYTES=52428800\n'
    printf 'INKNOWLEDGE_ALLOW_WRITE=false\n'
    printf 'INKNOWLEDGE_ALLOW_DELETE=false\n'
    printf 'INKNOWLEDGE_UPLOAD_ROOTS=/data/uploads\n'
    printf 'INKNOWLEDGE_MAX_UPLOAD_BYTES=52428800\n'
    printf 'INKNOWLEDGE_TEMPLATE_ROOTS=/app/templates\n'
    printf 'INKNOWLEDGE_MAX_TEMPLATE_BYTES=1048576\n'
    printf 'INKNOWLEDGE_MAX_BATCH_ITEMS=100\n'
  } > "$ENV_FILE"
fi

mkdir -p "$PROJECT_DIR/downloads" "$PROJECT_DIR/uploads" "$PROJECT_DIR/templates"
if [ "$BUILD_LOCAL" = "true" ]; then
  docker build --tag "$IMAGE" "$PROJECT_DIR"
else
  docker pull "$IMAGE"
fi
docker run --rm --entrypoint python "$IMAGE" -c 'import inknowledge_mcp; print(inknowledge_mcp.__version__)'

if command -v codex >/dev/null 2>&1; then
  if codex mcp get "$SERVER_NAME" >/dev/null 2>&1; then
    echo "MCP $SERVER_NAME is already registered; keeping the current entry."
  else
    codex mcp add "$SERVER_NAME" -- sh "$PROJECT_DIR/run-docker.sh"
  fi
else
  echo "Codex CLI not found; register $PROJECT_DIR/run-docker.sh as an STDIO MCP command."
fi

echo "InKnowledge MCP is installed. Restart the MCP host and call inknowledge_check_connection."
echo "For uploads, copy files into $PROJECT_DIR/uploads and use /data/uploads/<name> in tool calls."
