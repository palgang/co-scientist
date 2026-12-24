#!/usr/bin/env bash
# Let the repository's deploy workflow roll out releases, without a stored key. Run once, after
# deploy.sh, as a project Owner. Idempotent. Usage:
#   PROJECT=my-project [REGION=europe-west4] deploy/gcp/github.sh REPOSITORY_ID
# REPOSITORY_ID is GitHub's numeric id: gh api repos/OWNER/NAME --jq .id
#
# GitHub signs a short-lived token for each workflow job. Google accepts it only from this
# repository, for a job on main in the "production" environment, and lets that job act as the
# deployer account, which can push images and update the service and the job, nothing else.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ID="${1:-}"
if [[ ! "$REPO_ID" =~ ^[0-9]+$ ]]; then
  echo "usage: github.sh REPOSITORY_ID (a number)" >&2
  exit 2
fi
# shellcheck source=deploy/gcp/env.sh
source "$HERE/env.sh"

CONDITION="assertion.repository_id == '$REPO_ID'"
CONDITION+=" && assertion.environment == 'production'"
CONDITION+=" && assertion.ref == 'refs/heads/main'"
PROJECT_NUMBER="$(gc projects describe "$PROJECT" --format='value(projectNumber)')"
POOL_PATH="projects/$PROJECT_NUMBER/locations/global/workloadIdentityPools/$POOL"
PROVIDER_FLAGS=(--location global --workload-identity-pool "$POOL")

echo "==> APIs"
gc services enable iam.googleapis.com iamcredentials.googleapis.com sts.googleapis.com

echo "==> Service account $DEPLOYER_SA"
gc iam service-accounts describe "$DEPLOYER_SA" >/dev/null 2>&1 \
  || gc iam service-accounts create "${DEPLOYER_SA%%@*}" --display-name "Co-Scientist deployer"

echo "==> Workload identity pool $POOL"
# A deleted pool or provider keeps its name for 30 days, so bring it back instead of creating it.
state="$(gc iam workload-identity-pools describe "$POOL" --location global \
  --format 'value(state)' 2>/dev/null || true)"
case "$state" in
  ACTIVE) ;;
  DELETED) gc iam workload-identity-pools undelete "$POOL" --location global ;;
  *) gc iam workload-identity-pools create "$POOL" --location global ;;
esac
state="$(gc iam workload-identity-pools providers describe github "${PROVIDER_FLAGS[@]}" \
  --format 'value(state)' 2>/dev/null || true)"
if [[ "$state" == DELETED ]]; then
  gc iam workload-identity-pools providers undelete github "${PROVIDER_FLAGS[@]}"
fi
verb=create-oidc
[[ -n "$state" ]] && verb=update-oidc
gc iam workload-identity-pools providers "$verb" github "${PROVIDER_FLAGS[@]}" \
  --issuer-uri https://token.actions.githubusercontent.com \
  --attribute-mapping "google.subject=assertion.sub,attribute.repository_id=assertion.repository_id" \
  --attribute-condition "$CONDITION"

echo "==> Permissions"
gc iam service-accounts add-iam-policy-binding "$DEPLOYER_SA" --condition None \
  --member "principalSet://iam.googleapis.com/$POOL_PATH/attribute.repository_id/$REPO_ID" \
  --role roles/iam.workloadIdentityUser >/dev/null
gc artifacts repositories add-iam-policy-binding "$REPO" --location "$REGION" \
  --member "serviceAccount:$DEPLOYER_SA" --role roles/artifactregistry.writer >/dev/null
gc run services add-iam-policy-binding "$SERVICE" --region "$REGION" \
  --member "serviceAccount:$DEPLOYER_SA" --role roles/run.developer >/dev/null
gc run jobs add-iam-policy-binding "$JOB" --region "$REGION" \
  --member "serviceAccount:$DEPLOYER_SA" --role roles/run.developer >/dev/null
# Deploying a service or job that runs as an identity requires being allowed to act as it.
for sa in "$API_SA" "$WORKER_SA"; do
  gc iam service-accounts add-iam-policy-binding "$sa" --condition None \
    --member "serviceAccount:$DEPLOYER_SA" --role roles/iam.serviceAccountUser >/dev/null
done

cat <<END
Done. Set these repository variables on GitHub (Settings > Secrets and variables > Actions >
Variables). They are not secrets.
  GCP_PROJECT                     $PROJECT
  GCP_REGION                      $REGION
  GCP_WORKLOAD_IDENTITY_PROVIDER  $POOL_PATH/providers/github
END
