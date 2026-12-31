"""
Prepare an update of SchemaStore's copy of partial-poe.json after a release.

Used by .github/workflows/schemastore.yml
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from http.client import HTTPException
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen

if TYPE_CHECKING:
    from collections.abc import Sequence

POE_REPO_URL = "https://github.com/nat-n/poethepoet"
UPSTREAM_REPO = "SchemaStore/schemastore"
UPSTREAM_URL = f"https://github.com/{UPSTREAM_REPO}.git"
UPSTREAM_SCHEMA = "src/schemas/json/partial-poe.json"
BASE_BRANCH = "master"
FORK_OWNER = "nat-n"
FORK_URL = f"https://github.com/{FORK_OWNER}/schemastore.git"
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


def pr_body(tag: str) -> str:
    return (
        "Updates partial-poe.json to the version generated for "
        f"[poethepoet {tag}]({POE_REPO_URL}/releases/tag/{tag}).\n\n"
        "Copied unchanged from "
        f"{POE_REPO_URL}/blob/{tag}/docs/_static/partial-poe.json"
    )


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


def publish(tag: str, clone_dir: Path, *, dry_run: bool = False) -> None:
    """
    Push the prepared commit to the fork, and link to where the PR can be opened
    """
    if dry_run:
        write_summary("Dry run: nothing was pushed. A real run would show this:\n")
    else:
        # Replace whatever an earlier release left on the branch
        _git(
            *("push", "--force", FORK_URL, f"HEAD:refs/heads/{FORK_BRANCH}"),
            cwd=clone_dir,
        )

    if pr_url := find_open_pr():
        write_summary(
            f"The [open SchemaStore PR]({pr_url}) now contains the schema from {tag}. "
            "Update its title and description to:\n\n"
            f"```\n{pr_title(tag)}\n\n{pr_body(tag)}\n```"
        )
    else:
        write_summary(f"[Open the SchemaStore PR for {tag}]({compare_url(tag)})")


def compare_url(tag: str) -> str:
    """
    A link to GitHub's form for opening a PR from the fork, with the content filled in
    """
    query = urlencode({"quick_pull": 1, "title": pr_title(tag), "body": pr_body(tag)})
    return (
        f"https://github.com/{UPSTREAM_REPO}/compare/"
        f"{BASE_BRANCH}...{FORK_OWNER}:{FORK_BRANCH}?{query}"
    )


def find_open_pr() -> str | None:
    """
    Get the URL of a PR that is already open from the fork's branch. If the lookup fails
    then return None, since the PR form also links to an existing PR.
    """
    query = urlencode({"head": f"{FORK_OWNER}:{FORK_BRANCH}", "state": "open"})
    request = Request(f"https://api.github.com/repos/{UPSTREAM_REPO}/pulls?{query}")
    if token := os.environ.get("GH_TOKEN"):
        request.add_header("Authorization", f"Bearer {token}")

    try:
        with urlopen(request, timeout=10) as response:
            pull_requests = json.load(response)
    except (OSError, ValueError, HTTPException) as error:
        print(f"Couldn't check for an open PR: {error}", file=sys.stderr)
        return None

    return pull_requests[0]["html_url"] if pull_requests else None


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
    publish_parser = subparsers.add_parser(
        "publish", help="Push the commit to the fork and link to the PR form"
    )
    for subparser in (prepare_parser, publish_parser):
        subparser.add_argument("--tag", required=True, help="The release tag")
        subparser.add_argument(
            "--clone-dir", required=True, type=Path, help="The clone of SchemaStore"
        )
    publish_parser.add_argument(
        "--dry-run", action="store_true", help="Show the link without pushing"
    )

    args = parser.parse_args(argv)
    if args.command == "publish":
        publish(args.tag, args.clone_dir, dry_run=args.dry_run)
        return

    ready = prepare(args.tag, args.clone_dir)
    _append_to_env_file("GITHUB_OUTPUT", f"ready={str(ready).lower()}")


if __name__ == "__main__":
    main()
