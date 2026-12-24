#!/usr/bin/env bash
# Move an existing deployment to a release. Usage, from a checkout of the release's tag:
#   PROJECT=my-project [REGION=europe-west4] deploy/gcp/rollout.sh v1.2.3
# Builds and pushes the image with the local Docker, unless this release already has one, then
# changes only the image of the worker job and the API service. Settings, access and everything
# else deploy.sh manages stay as they are. The deploy workflow runs this; see
# docs/development.md, "Releases".
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
TAG="${1:-}"
if [[ ! "$TAG" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  echo "usage: rollout.sh vMAJOR.MINOR.PATCH" >&2
  exit 2
fi
# shellcheck source=deploy/gcp/env.sh
source "$HERE/env.sh"
TARGET="$IMAGE:$TAG"

gc auth configure-docker "$REGION-docker.pkg.dev"
if docker manifest inspect "$TARGET" >/dev/null 2>&1; then
  echo "==> Image $TARGET exists; reusing it"
else
  echo "==> Image $TARGET"
  docker build --platform linux/amd64 -f "$HERE/Dockerfile" -t "$TARGET" "$ROOT"
  docker push "$TARGET"
fi

echo "==> Worker job $JOB"
gc run jobs update "$JOB" --region "$REGION" --image "$TARGET"
echo "==> API service $SERVICE"
gc run services update "$SERVICE" --region "$REGION" --image "$TARGET"

job_image="$(gc run jobs describe "$JOB" --region "$REGION" \
  --format 'value(spec.template.spec.template.spec.containers[0].image)')"
service_image="$(gc run services describe "$SERVICE" --region "$REGION" \
  --format 'value(spec.template.spec.containers[0].image)')"
if [[ "$job_image" != "$TARGET" || "$service_image" != "$TARGET" ]]; then
  echo "error: expected $TARGET; the job has $job_image, the service $service_image" >&2
  exit 1
fi
echo "Deployed $TAG"
