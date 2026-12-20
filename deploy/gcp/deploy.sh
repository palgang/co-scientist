#!/usr/bin/env bash
# Deploy (or update) Co-Scientist for a team in one GCP project. Idempotent: run it again to
# roll out a new image or settings. Usage:
#   PROJECT=my-project [REGION=europe-west4] deploy/gcp/deploy.sh --admin you@example.com \
#       [--config co-scientist.toml]
# Creates only the resources named in env.sh; teardown.sh removes them.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
# shellcheck source=deploy/gcp/env.sh
source "$HERE/env.sh"

ADMINS=""
CONFIG=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --admin) ADMINS="${ADMINS:+$ADMINS,}$2"; shift 2 ;;
    --config) CONFIG="$2"; shift 2 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done
if [[ -z "$ADMINS" ]]; then
  echo "error: name at least one administrator with --admin EMAIL" >&2
  exit 2
fi

step() { echo "==> $*"; }
exists() { "$@" >/dev/null 2>&1; }

PROJECT_NUMBER="$(gc projects describe "$PROJECT" --format='value(projectNumber)')"
TAG="$(git -C "$ROOT" rev-parse --short HEAD 2>/dev/null || date +%s)"

step "APIs"
gc services enable "${SERVICES[@]}" \
  || echo "warning: could not enable APIs; continuing in case they are already enabled" >&2

step "Artifact Registry repository $REPO"
exists gc artifacts repositories describe "$REPO" --location "$REGION" \
  || gc artifacts repositories create "$REPO" --location "$REGION" --repository-format docker

step "Bucket gs://$BUCKET"
exists gc storage buckets describe "gs://$BUCKET" \
  || gc storage buckets create "gs://$BUCKET" --location "$REGION" \
       --uniform-bucket-level-access --public-access-prevention

step "Service accounts"
for sa in "$API_SA" "$WORKER_SA" "$BUILD_SA"; do
  exists gc iam service-accounts describe "$sa" \
    || gc iam service-accounts create "${sa%%@*}" --display-name "Co-Scientist ${sa%%@*}"
done
for sa in "$API_SA" "$WORKER_SA"; do
  gc storage buckets add-iam-policy-binding "gs://$BUCKET" \
    --member "serviceAccount:$sa" --role roles/storage.objectUser >/dev/null
done
gc projects add-iam-policy-binding "$PROJECT" --condition None \
  --member "serviceAccount:$WORKER_SA" --role roles/aiplatform.user >/dev/null

step "Image $IMAGE:$TAG (built as $BUILD_SA)"
exists gc storage buckets describe "gs://$BUILD_SOURCE_BUCKET" \
  || gc storage buckets create "gs://$BUILD_SOURCE_BUCKET" --location "$REGION" \
       --uniform-bucket-level-access --public-access-prevention
gc storage buckets add-iam-policy-binding "gs://$BUILD_SOURCE_BUCKET" \
  --member "serviceAccount:$BUILD_SA" --role roles/storage.objectViewer >/dev/null
gc artifacts repositories add-iam-policy-binding "$REPO" --location "$REGION" \
  --member "serviceAccount:$BUILD_SA" --role roles/artifactregistry.writer >/dev/null
gc projects add-iam-policy-binding "$PROJECT" --condition None \
  --member "serviceAccount:$BUILD_SA" --role roles/logging.logWriter >/dev/null
gc builds submit "$ROOT" --region "$REGION" --config "$HERE/cloudbuild.yaml" \
  --service-account "projects/$PROJECT/serviceAccounts/$BUILD_SA" \
  --gcs-source-staging-dir "gs://$BUILD_SOURCE_BUCKET/source" \
  --substitutions "_IMAGE=$IMAGE:$TAG"

COMMON_ENV="CO_SCIENTIST_HOSTED_STORE=gs://$BUCKET,CO_SCIENTIST_ADMINS=$ADMINS"
COMMON_ENV+=",CO_SCIENTIST_WORKER_JOB=projects/$PROJECT/locations/$REGION/jobs/$JOB"

step "Worker job $JOB"
JOB_FLAGS=(--image "$IMAGE:$TAG" --region "$REGION" --service-account "$WORKER_SA"
  --args hosted,worker --set-env-vars "$COMMON_ENV" --tasks 1 --max-retries 0
  --task-timeout 5h --cpu 1 --memory 1Gi)
if exists gc run jobs describe "$JOB" --region "$REGION"; then
  gc run jobs update "$JOB" "${JOB_FLAGS[@]}"
else
  gc run jobs create "$JOB" "${JOB_FLAGS[@]}"
fi
# Both identities start executions of the job (the worker continues its own runs) and act as
# the worker identity when they do.
for sa in "$API_SA" "$WORKER_SA"; do
  gc run jobs add-iam-policy-binding "$JOB" --region "$REGION" \
    --member "serviceAccount:$sa" --role roles/run.developer >/dev/null
  gc iam service-accounts add-iam-policy-binding "$WORKER_SA" \
    --member "serviceAccount:$sa" --role roles/iam.serviceAccountUser >/dev/null
done

step "API service $SERVICE (min 0 instances, behind IAP)"
AUDIENCE="/projects/$PROJECT_NUMBER/locations/$REGION/services/$SERVICE"
gc run deploy "$SERVICE" --image "$IMAGE:$TAG" --region "$REGION" \
  --service-account "$API_SA" --set-env-vars "$COMMON_ENV,CO_SCIENTIST_IAP_AUDIENCE=$AUDIENCE" \
  --min-instances 0 --max-instances 2 --cpu 1 --memory 512Mi --concurrency 40 \
  --no-allow-unauthenticated --iap
gc run services add-iam-policy-binding "$SERVICE" --region "$REGION" \
  --member "serviceAccount:service-$PROJECT_NUMBER@gcp-sa-iap.iam.gserviceaccount.com" \
  --role roles/run.invoker >/dev/null

if [[ -n "$CONFIG" ]]; then
  step "Model configuration from $CONFIG"
  gc storage cp "$CONFIG" "gs://$BUCKET/team/co-scientist.toml"
fi

step "Team access for administrators"
IFS=',' read -ra admin_list <<<"$ADMINS"
for admin in "${admin_list[@]}"; do "$HERE/team.sh" add "$admin"; done

URL="$(gc run services describe "$SERVICE" --region "$REGION" --format 'value(status.url)')"
echo "Deployed: $URL"
echo "Add members with: PROJECT=$PROJECT REGION=$REGION $HERE/team.sh add EMAIL"
