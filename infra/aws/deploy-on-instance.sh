#!/usr/bin/env bash
set -euo pipefail

archive_path="$1"
release_sha="$2"
region="ap-northeast-2"
secret_id="finpath-seoul/backend-env"

umask 077
mkdir -p /run/finpath

image="finpath-backend:$release_sha"
docker load --input "$archive_path" >/dev/null
docker image inspect "$image" >/dev/null
aws secretsmanager get-secret-value \
  --secret-id "$secret_id" \
  --region "$region" \
  --query SecretString \
  --output text > /run/finpath/backend.env
chmod 600 /run/finpath/backend.env

previous_image="$(docker inspect --format '{{.Image}}' finpath-api 2>/dev/null || true)"
restore_previous() {
  docker rm -f finpath-api >/dev/null 2>&1 || true
  if [[ -n "$previous_image" ]]; then
    docker run -d \
      --name finpath-api \
      --restart unless-stopped \
      --env-file /run/finpath/backend.env \
      -p 127.0.0.1:8000:8000 \
      "$previous_image" >/dev/null
    echo "Previous backend image restored" >&2
  fi
}

docker rm -f finpath-api >/dev/null 2>&1 || true
if ! docker run -d \
  --name finpath-api \
  --restart unless-stopped \
  --env-file /run/finpath/backend.env \
  -p 127.0.0.1:8000:8000 \
  "$image" >/dev/null; then
  restore_previous
  exit 1
fi

for attempt in $(seq 1 30); do
  if curl --fail --silent http://127.0.0.1:8000/api/health >/dev/null; then
    echo "Backend health check passed"
    for old_tag in $(docker image ls finpath-backend --format '{{.Repository}}:{{.Tag}}'); do
      old_id="$(docker image inspect --format '{{.Id}}' "$old_tag")"
      if [[ "$old_tag" != "$image" && "$old_id" != "$previous_image" ]]; then
        docker image rm "$old_tag" >/dev/null 2>&1 || true
      fi
    done
    exit 0
  fi
  sleep 2
done

echo "Backend health check failed" >&2
restore_previous
exit 1
