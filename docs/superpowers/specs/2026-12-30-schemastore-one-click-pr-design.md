# One-click SchemaStore PR after a release — Design

**Status:** Drafted 2026-12-30, approved 2026-12-31.
**Author:** Design produced collaboratively with Claude.

## Intent

Each poe release can change `docs/_static/partial-poe.json`, but getting it into
SchemaStore is a manual job that gets missed: no PR was found for v0.48.0, and the
v0.49.0 one was opened by a contributor a month after the release.

After a release, CI should prepare the update and show a link in the workflow summary that
opens a prefilled PR. The maintainer clicks "Create pull request".

**Non-goals:** opening or merging the PR automatically, changing how the schema is
generated, and updating SchemaStore's test files.

**Must not:** store a token that can write to the maintainer's other repos, or let a
SchemaStore problem block or undo a release.

## Approaches

| Approach | Trade-off |
|---|---|
| Fully automatic PR | Nothing to click, but needs a classic PAT that can write to all the maintainer's public repos |
| **One-click PR (picked)** | One click per release. The only stored credential is a key for the SchemaStore fork |
| Local poe task | No stored credential, but still relies on remembering to run it |

## Design

A separate workflow, `.github/workflows/schemastore.yml`. A `schemastore-pr` job in
`ci.yml` calls it, with `needs: [pypi-publish]` so that it only runs once a release is on
PyPI, and it uses the same commit as that release. Nothing depends on it.

The workflow can also be started by hand. From a release tag it is a dry run by default,
or a real run to retry an update. From a branch it is always a dry run, so an unreleased
schema can't be pushed. Dry runs don't use the deploy key.

The logic lives in a stdlib-only `scripts/schemastore_pr.py` with a `--dry-run` flag, so
it can be tried locally and the workflow stays thin.

1. **Skip pre-releases.** Continue only for tags of the form `vX.Y.Z`.
2. **Compare** the tag's `partial-poe.json` with the copy on SchemaStore's `master`,
   ignoring the top-level `$comment`, which contains the poe version and so changes
   every release. If nothing else differs, stop.
3. **Commit** the file, copied as is, on top of SchemaStore's current `master`. This
   needs a full clone (about 50 MB), because the fork is far behind and pushing from a
   shallow clone may be rejected.
4. **Validate** with SchemaStore's own `cli.js check`, for both `partial-poe.json` and
   `pyproject.json` (which has the poe test files).
5. **Force-push** to a fixed `update-partial-poe` branch on `nat-n/schemastore`. If an
   earlier PR from that branch is still open, this updates it.
6. **Show the link** in the workflow run's summary: the prefilled PR link, or a link to
   the existing PR if one is open. If the job stopped at step 1 or 2, the summary says
   why instead.

The prefilled PR is titled `Update partial-poe.json for poethepoet vX.Y.Z`, matching
earlier ones, and its body links to the release and the source file at that tag.

### Credentials

- `SCHEMASTORE_DEPLOY_KEY`: the private half of a deploy key with write access to
  `nat-n/schemastore` only. It doesn't expire. Only the push step can see it, so
  SchemaStore's npm dependencies never run with it in their environment.
- The built-in `GITHUB_TOKEN`, read-only, to look up an existing open PR.

### Failures

A failed job marks the run red but leaves the release alone. It can be re-run from the
Actions page for 30 days. A missing key fails with a message that names the secret.

## Setup (maintainer, once)

1. Generate an SSH key pair.
2. Add the public key to `nat-n/schemastore` as a deploy key with write access.
3. Add the private key to `nat-n/poethepoet` as the `SCHEMASTORE_DEPLOY_KEY` secret.

## To test first

GitHub's docs don't say whether a deploy key may push commits containing workflow file
changes, which SchemaStore's `master` has relative to the fork. Before building the rest,
push SchemaStore's `master` to a test branch on the fork using the key. If that is
rejected, the fork has to be synced by hand (the "Sync fork" button) before each release,
and this design should be reconsidered.

## Calls made here, open to correction

- Use one fixed branch instead of one per release.
- Commit as `github-actions[bot]`. The PR itself is opened by the maintainer.

## Decided by the maintainer

- The link goes in the workflow summary rather than an issue, which would be noisier.
- A separate workflow that CI calls, so that it is easier to test.
