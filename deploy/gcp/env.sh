# shellcheck shell=bash
# Names of everything the deployment creates. Sourced by the scripts next to it.
# Override PROJECT and REGION in the environment; the rest follows from them.

PROJECT="${PROJECT:-$(gcloud config get-value project 2>/dev/null)}"
REGION="${REGION:-europe-west4}"
if [[ -z "$PROJECT" ]]; then
  echo "error: set PROJECT (or gcloud config set project ...)" >&2
  exit 1
fi

NAME="co-scientist"
REPO="$NAME"                                     # Artifact Registry repository
IMAGE="$REGION-docker.pkg.dev/$PROJECT/$REPO/app"
SERVICE="$NAME-api"                              # Cloud Run service (behind IAP)
JOB="$NAME-worker"                               # Cloud Run job (one execution per run segment)
BUCKET="$PROJECT-$NAME"                          # runs, team settings, audit, spend
API_SA="$NAME-api@$PROJECT.iam.gserviceaccount.com"
WORKER_SA="$NAME-worker@$PROJECT.iam.gserviceaccount.com"
BUILD_SA="$NAME-build@$PROJECT.iam.gserviceaccount.com"   # builds the image (Cloud Build)
DEPLOYER_SA="$NAME-deployer@$PROJECT.iam.gserviceaccount.com"  # rolls out releases (github.sh)
POOL="$NAME-github"                              # workload identity pool for GitHub Actions
BUILD_SOURCE_BUCKET="${PROJECT}_cloudbuild"              # Cloud Build's own source bucket
SERVICES=(run.googleapis.com artifactregistry.googleapis.com cloudbuild.googleapis.com
  iap.googleapis.com aiplatform.googleapis.com storage.googleapis.com)

gc() { gcloud --project "$PROJECT" --quiet "$@"; }
