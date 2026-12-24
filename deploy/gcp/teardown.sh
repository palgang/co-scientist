#!/usr/bin/env bash
# Remove everything deploy.sh and github.sh created. The data bucket (runs, settings, audit) is kept unless
# --delete-data is given. APIs stay enabled. Usage:
#   PROJECT=my-project [REGION=europe-west4] deploy/gcp/teardown.sh [--delete-data]
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=deploy/gcp/env.sh
source "$HERE/env.sh"

DELETE_DATA=false
[[ "${1:-}" == "--delete-data" ]] && DELETE_DATA=true
quietly() { "$@" >/dev/null 2>&1 || true; }  # gone already is fine

echo "==> API service $SERVICE";  quietly gc run services delete "$SERVICE" --region "$REGION"
echo "==> Worker job $JOB";       quietly gc run jobs delete "$JOB" --region "$REGION"
echo "==> Artifact Registry repository $REPO (images)"
quietly gc artifacts repositories delete "$REPO" --location "$REGION"
echo "==> Project roles of the worker and build identities"
quietly gc projects remove-iam-policy-binding "$PROJECT" --condition None \
  --member "serviceAccount:$WORKER_SA" --role roles/aiplatform.user
quietly gc projects remove-iam-policy-binding "$PROJECT" --condition None \
  --member "serviceAccount:$BUILD_SA" --role roles/logging.logWriter
echo "==> Build source uploads"
quietly gc storage rm --recursive "gs://$BUILD_SOURCE_BUCKET/source"
echo "==> GitHub Actions access"
quietly gc iam workload-identity-pools delete "$POOL" --location global
echo "==> Service accounts"
for sa in "$API_SA" "$WORKER_SA" "$BUILD_SA" "$DEPLOYER_SA"; do quietly gc iam service-accounts delete "$sa"; done
if $DELETE_DATA; then
  echo "==> Bucket gs://$BUCKET and all run data"
  quietly gc storage rm --recursive "gs://$BUCKET"
else
  echo "Kept gs://$BUCKET (run data). Remove it with --delete-data."
fi
echo "Removed. At rest nothing of the deployment remains billed$($DELETE_DATA || echo ' except the bucket')."
