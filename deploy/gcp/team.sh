#!/usr/bin/env bash
# Manage who can open the team's deployment (the IAP access list). Usage:
#   PROJECT=my-project deploy/gcp/team.sh add|remove EMAIL
#   PROJECT=my-project deploy/gcp/team.sh list
# Administrators are kept in the app's team settings, not here.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=deploy/gcp/env.sh
source "$HERE/env.sh"

IAP=(--resource-type cloud-run --service "$SERVICE" --region "$REGION")
case "${1:-}" in
  add)
    gc iap web add-iam-policy-binding "${IAP[@]}" \
      --member "user:${2:?EMAIL}" --role roles/iap.httpsResourceAccessor --condition None >/dev/null
    echo "added $2" ;;
  remove)
    gc iap web remove-iam-policy-binding "${IAP[@]}" \
      --member "user:${2:?EMAIL}" --role roles/iap.httpsResourceAccessor --all >/dev/null
    echo "removed $2" ;;
  list)
    gc iap web get-iam-policy "${IAP[@]}" \
      --flatten 'bindings[].members' --filter 'bindings.role:roles/iap.httpsResourceAccessor' \
      --format 'value(bindings.members)' ;;
  *) echo "usage: team.sh add|remove EMAIL | list" >&2; exit 2 ;;
esac
