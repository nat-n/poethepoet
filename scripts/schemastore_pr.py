"""
Prepare an update of SchemaStore's copy of partial-poe.json after a release.

Used by the schemastore-branch job in .github/workflows/ci.yml
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Sequence

UPSTREAM_REPO = "SchemaStore/schemastore"
UPSTREAM_URL = f"https://github.com/{UPSTREAM_REPO}.git"
UPSTREAM_SCHEMA = "src/schemas/json/partial-poe.json"
BASE_BRANCH = "master"
FORK_BRANCH = "update-partial-poe"
SCHEMA_SOURCE = Path(__file__).parent.parent / "docs" / "_static" / "partial-poe.json"

GIT_CONFIG = (
    *("-c", "user.name=github-actions[bot]"),
    *("-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com"),
    *("-c", "commit.gpgsign=false"),
)


def is_final_release(tag: str) -> bool:
    """
    Whether the tag has the form vX.Y.Z, i.e. isn't a pre-release
    """
    return bool(re.fullmatch(r"v\d+\.\d+\.\d+", tag))


def schema_changed(ours: str, theirs: str) -> bool:
    """
    Compare two JSON schemas, ignoring the top level $comment because it includes the
    poe version and so changes with every release
    """
    return _without_comment(ours) != _without_comment(theirs)


def _without_comment(schema: str) -> dict[str, Any]:
    return {key: val for key, val in json.loads(schema).items() if key != "$comment"}


def pr_title(tag: str) -> str:
    return f"Update partial-poe.json for poethepoet {tag}"


def write_summary(text: str) -> None:
    """
    Print the text, and add it to the workflow summary when running in CI
    """
    print(text)
    _append_to_env_file("GITHUB_STEP_SUMMARY", text)


def prepare(tag: str, clone_dir: Path) -> bool:
    """
    Clone SchemaStore and commit the schema from this release on top, if it changed.
    Returns whether there is a commit ready to publish.
    """
    if not is_final_release(tag):
        write_summary(f"No SchemaStore PR needed: {tag} is not a final release.")
        return False

    # Not a shallow clone, because pushing from one to an outdated fork may be rejected
    _git("clone", "--single-branch", "--branch", BASE_BRANCH, UPSTREAM_URL, clone_dir)

    target = clone_dir / UPSTREAM_SCHEMA
    if not target.is_file():
        sys.exit(f"SchemaStore no longer has a file at {UPSTREAM_SCHEMA}")

    if not schema_changed(
        SCHEMA_SOURCE.read_text(encoding="utf-8"), target.read_text(encoding="utf-8")
    ):
        write_summary(
            f"No SchemaStore PR needed: the schema is already up to date with {tag}."
        )
        return False

    shutil.copyfile(SCHEMA_SOURCE, target)
    _git("switch", "--create", FORK_BRANCH, cwd=clone_dir)
    _git("commit", "--message", pr_title(tag), "--", UPSTREAM_SCHEMA, cwd=clone_dir)
    return True


def _git(*args: str | Path, cwd: Path | None = None) -> None:
    subprocess.run(("git", *GIT_CONFIG, *args), cwd=cwd, check=True)


def _append_to_env_file(env_var: str, line: str) -> None:
    """
    Append to one of the files that GitHub Actions uses for step output, if available
    """
    if file_path := os.environ.get(env_var):
        with Path(file_path).open("a", encoding="utf-8") as env_file:
            env_file.write(f"{line}\n")


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    prepare_parser = subparsers.add_parser(
        "prepare", help="Commit the schema to a new clone of SchemaStore"
    )
    prepare_parser.add_argument("--tag", required=True, help="The release tag")
    prepare_parser.add_argument(
        "--clone-dir", required=True, type=Path, help="Where to clone SchemaStore"
    )

    args = parser.parse_args(argv)
    ready = prepare(args.tag, args.clone_dir)
    _append_to_env_file("GITHUB_OUTPUT", f"ready={str(ready).lower()}")


if __name__ == "__main__":
    main()
