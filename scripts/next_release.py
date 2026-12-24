"""Print the version of the next release, and of the one before it.

    git tag --list 'v*' | python3 scripts/next_release.py patch|minor|major

Reads the existing tags on standard input and prints the next tag, then the latest release tag on
a second line (left out when there is none: the first release is v0.1.0 whatever the bump). Tags
that are not vMAJOR.MINOR.PATCH are ignored. Standard library only, so the release workflow runs
it on the runner's own Python; see docs/development.md, "Releases".
"""

from __future__ import annotations

import re
import sys

FIRST = "v0.1.0"
TAG = re.compile(r"v(\d+)\.(\d+)\.(\d+)")


def next_release(bump: str, tags: list[str]) -> list[str]:
    versions = [tuple(map(int, m.groups())) for tag in tags if (m := TAG.fullmatch(tag))]
    if not versions:
        return [FIRST]
    major, minor, patch = max(versions)
    following = {
        "major": f"v{major + 1}.0.0",
        "minor": f"v{major}.{minor + 1}.0",
        "patch": f"v{major}.{minor}.{patch + 1}",
    }[bump]
    return [following, f"v{major}.{minor}.{patch}"]


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in {"major", "minor", "patch"}:
        sys.exit("usage: next_release.py patch|minor|major < tags")
    print("\n".join(next_release(sys.argv[1], sys.stdin.read().split())))
