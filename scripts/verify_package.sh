#!/usr/bin/env bash
# Check that the built co-scientist wheel installs and runs on its own.
#
#     uv build --clear
#     scripts/verify_package.sh            # or: scripts/verify_package.sh path/to/dist
#
# It installs the wheel, without extras, into a new virtual environment in a temporary
# directory, pins its dependencies to the versions in uv.lock, and runs `co-scientist --help`
# there with an empty environment: no API keys, no provider credentials, and a working
# directory outside the repository, so the import cannot fall back on ./src. It then checks that
# the package was imported from the virtual environment and that no optional provider
# dependency (google-genai) was installed. CI runs it after `uv build`; see docs/development.md.
set -euo pipefail

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
dist="$(cd "${1:-$repo/dist}" && pwd)"
python_version="${UV_PYTHON:-3.12}"

shopt -s nullglob
wheels=("$dist"/co_scientist-*.whl)
sdists=("$dist"/co_scientist-*.tar.gz)
shopt -u nullglob
if [[ ${#wheels[@]} -ne 1 || ${#sdists[@]} -ne 1 ]]; then
    echo "error: expected one wheel and one sdist in $dist, found ${#wheels[@]} and ${#sdists[@]}" >&2
    echo "hint: run 'uv build --clear' first" >&2
    exit 1
fi
wheel="${wheels[0]}"
echo "wheel: $(basename "$wheel")"
echo "sdist: $(basename "${sdists[0]}")"

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

# Base runtime dependencies only (no dev group, no extras), at the versions and hashes in uv.lock.
uv export --project "$repo" --locked --no-dev --no-emit-project --format requirements-txt \
    --quiet --output-file "$work/constraints.txt"

uv venv --quiet --no-project --python "$python_version" "$work/venv"
uv pip install --quiet --python "$work/venv/bin/python" --constraint "$work/constraints.txt" "$wheel"

# From here on: run from the temporary directory, with only PATH and HOME set.
cd "$work"
run() { env -i HOME="$work" PATH="$work/venv/bin:/usr/bin:/bin" "$@"; }

echo "--- co-scientist --help"
run co-scientist --help

echo "--- import location and optional dependencies"
run python -I - "$work/venv" <<'PY'
import importlib.metadata
import sys
from pathlib import Path

import co_scientist

venv = Path(sys.argv[1]).resolve()
location = Path(co_scientist.__file__).resolve()
print(f"co_scientist imported from {location}")
if not location.is_relative_to(venv):
    sys.exit(f"error: co_scientist was not imported from the test environment ({venv})")
try:
    importlib.metadata.distribution("google-genai")
except importlib.metadata.PackageNotFoundError:
    pass
else:
    sys.exit("error: google-genai is installed, but the base install must not need it")
print("google-genai (optional 'gemini' extra) is not installed, as expected")
PY

echo "package verification passed"
