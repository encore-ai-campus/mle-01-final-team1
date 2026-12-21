#!/usr/bin/env bash
set -euo pipefail

bucket="$1"
region="ap-northeast-2"
secret_id="finpath-seoul/backend-env"
release_dir="/srv/finpath/release"

umask 077
mkdir -p "$release_dir" /run/finpath
aws s3 cp "s3://$bucket/release/app.tar.gz" /tmp/finpath-release.tar.gz --region "$region" >/dev/null
tar -xzf /tmp/finpath-release.tar.gz -C "$release_dir"
cp -a "$release_dir/frontend/." /srv/finpath/frontend/
cp -a "$release_dir/backend/." /srv/finpath/backend/
chmod -R a+rX /srv/finpath/frontend /srv/finpath/backend

docker build -q -t finpath-backend:release /srv/finpath/backend
aws secretsmanager get-secret-value \
  --secret-id "$secret_id" \
  --region "$region" \
  --query SecretString \
  --output text > /run/finpath/backend.env
chmod 600 /run/finpath/backend.env

docker rm -f finpath-api >/dev/null 2>&1 || true
docker run -d \
  --name finpath-api \
  --restart unless-stopped \
  --env-file /run/finpath/backend.env \
  -p 127.0.0.1:8000:8000 \
  finpath-backend:release >/dev/null

for attempt in $(seq 1 30); do
  if curl --fail --silent http://127.0.0.1:8000/api/health >/dev/null; then
    echo "Backend health check passed"
    exit 0
  fi
  sleep 2
done

echo "Backend health check failed" >&2
exit 1
