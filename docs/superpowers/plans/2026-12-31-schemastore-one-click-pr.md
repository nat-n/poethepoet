# One-click SchemaStore PR Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** After each release, CI pushes the new `partial-poe.json` to the SchemaStore fork and shows a prefilled PR link in the workflow summary.

**Architecture:** `scripts/schemastore_pr.py` has two subcommands. `prepare` decides whether there is anything to submit, clones SchemaStore and commits the file. `publish` pushes the branch and writes the link. A `schemastore-branch` job in `ci.yml` runs SchemaStore's validation between the two, so npm dependencies never run with the deploy key.

**Tech Stack:** Python stdlib, git, pytest, GitHub Actions, SchemaStore's `cli.js` (Node 20).

**Spec:** `docs/superpowers/specs/2026-12-30-schemastore-one-click-pr-design.md`

## Global Constraints

- Work in a worktree on `feat/schemastore-one-click-pr`, branched from `origin/development`. The current checkout holds unrelated work.
- `schemastore_pr.py` uses only the stdlib and must run on Python 3.13 without installing the project.
- Upstream: `SchemaStore/schemastore`, base `master`. Fork: `nat-n/schemastore`. Branch: `update-partial-poe`.
- Schema path here: `docs/_static/partial-poe.json`. Path upstream: `src/schemas/json/partial-poe.json`.
- PR title and commit subject: `Update partial-poe.json for poethepoet vX.Y.Z`.
- Commit identity: `github-actions[bot] <41898282+github-actions[bot]@users.noreply.github.com>`.
- Secret name: `SCHEMASTORE_DEPLOY_KEY`, exposed only to the push step.
- No other job may depend on `schemastore-branch`.
- No single-character variable names, use the walrus operator where applicable, and docstrings take at least three lines.
- `poe format`, `poe lint` and `poe types` pass before each commit.

## Review Focus

- The open PR lookup fails (rate limit, network): still show the prefilled link. Test: Task 3.
- The job is re-run, or the fork branch holds an older release's commit: the push still succeeds. Test: Task 3.
- SchemaStore moved or removed `partial-poe.json`: stop with a clear error instead of adding a stray file. Test: Task 2.
- `GITHUB_STEP_SUMMARY` and `GITHUB_OUTPUT` are unset (local run): print instead of crashing. Test: Task 2.
- The secret is missing or empty: fail with a message naming it. Check: Task 4.

---

### Task 1: Prove the deploy key can push

> **Superseded:** the job uses a fine-grained token, stored as `PUSH_TO_SCHEMASTORE_FORK`,
> instead of a deploy key. See the spec.

This is a gate. If the push is rejected, stop and go back to the maintainer.

**Files:** none.

- [ ] **Step 1 (maintainer): Create the key and add it to the fork**

```bash
ssh-keygen -t ed25519 -N "" -C "poethepoet schemastore job" -f ~/.ssh/schemastore_deploy_key
```

```bash
gh repo deploy-key add ~/.ssh/schemastore_deploy_key.pub -R nat-n/schemastore --title "poethepoet release job" --allow-write
```

- [ ] **Step 2: Push SchemaStore's `master` to a test branch using only that key**

Run from a scratch directory. `-F /dev/null` and `IdentitiesOnly` stop SSH falling back to a personal key, which would make the test meaningless.

```bash
git clone --single-branch https://github.com/SchemaStore/schemastore.git
```

```bash
GIT_SSH_COMMAND="ssh -F /dev/null -i $HOME/.ssh/schemastore_deploy_key -o IdentitiesOnly=yes -o IdentityAgent=none" git -C schemastore push git@github.com:nat-n/schemastore.git HEAD:refs/heads/deploy-key-test
```

Expected: `[new branch] HEAD -> deploy-key-test`. A rejection that mentions workflow files means the gate failed.

- [ ] **Step 3: Delete the test branch**

Same command, with `:refs/heads/deploy-key-test` as the refspec. Expected: `[deleted] deploy-key-test`.

- [ ] **Step 4 (maintainer): Store the private key as a secret, then delete the local copy**

```bash
gh secret set SCHEMASTORE_DEPLOY_KEY -R nat-n/poethepoet < ~/.ssh/schemastore_deploy_key
```

```bash
rm ~/.ssh/schemastore_deploy_key ~/.ssh/schemastore_deploy_key.pub
```

---

### Task 2: `prepare` — decide, clone and commit

**Files:**
- Create: `scripts/schemastore_pr.py`
- Test: `tests/test_schemastore_pr.py`

**Interfaces:**
- Produces:
  - Constants `UPSTREAM_URL` (https), `FORK_URL` (ssh), `BASE_BRANCH`, `FORK_BRANCH`, `SCHEMA_SOURCE: Path` (absolute, derived from `__file__`), `UPSTREAM_SCHEMA: str`
  - `is_final_release(tag: str) -> bool`
  - `schema_changed(ours: str, theirs: str) -> bool`
  - `pr_title(tag: str) -> str`
  - `write_summary(text: str) -> None`: prints, and appends to `$GITHUB_STEP_SUMMARY` if set
  - `prepare(tag: str, clone_dir: Path) -> bool`: true if a commit is ready to push
  - `main(argv: Sequence[str] | None = None) -> None`
  - CLI: `python scripts/schemastore_pr.py prepare --tag TAG --clone-dir DIR`, which appends `ready=true` or `ready=false` to `$GITHUB_OUTPUT` if set

- [ ] **Step 1: Write the test fixtures**

In `tests/test_schemastore_pr.py`:
- `schemastore_pr`: loads the script with `importlib.util.spec_from_file_location`.
- `upstream`: a local git repo on `master` with `src/schemas/json/partial-poe.json` containing `{"$comment": "Generated by poethepoet 0.1.0.", "type": "object"}`. Monkeypatches `UPSTREAM_URL` to it.
- `source_schema`: a temp file monkeypatched over `SCHEMA_SOURCE`, starting as `{"$comment": "Generated by poethepoet 0.2.0.", "type": "object", "title": "new"}`.
- An autouse fixture that unsets `GITHUB_STEP_SUMMARY`, `GITHUB_OUTPUT` and `GH_TOKEN`.

- [ ] **Step 2: Write the failing tests**

```python
@pytest.mark.parametrize(
    ("tag", "expected"),
    [
        ("v0.50.0", True),
        ("v1.2.13", True),
        ("v0.50.0rc1", False),
        ("v0.50.0a2", False),
        ("0.50.0", False),
        ("v0.50", False),
    ],
)
def test_is_final_release(schemastore_pr, tag, expected):
    assert schemastore_pr.is_final_release(tag) is expected


def test_schema_changed_ignores_only_top_level_comment(schemastore_pr):
    old = '{"$comment": "0.1.0", "items": {"$comment": "keep"}}'
    assert not schemastore_pr.schema_changed(old.replace("0.1.0", "0.2.0"), old)
    assert schemastore_pr.schema_changed(old.replace("keep", "edited"), old)


def test_prepare_commits_schema(schemastore_pr, upstream, source_schema, tmp_path):
    clone_dir = tmp_path / "clone"
    assert schemastore_pr.prepare("v0.2.0", clone_dir) is True
    committed = clone_dir / "src/schemas/json/partial-poe.json"
    assert committed.read_bytes() == source_schema.read_bytes()
    # git log -1 --format=%s|%an
    assert last_commit(clone_dir) == (
        "Update partial-poe.json for poethepoet v0.2.0|github-actions[bot]"
    )


def test_prepare_skips_prerelease(schemastore_pr, tmp_path, capsys):
    clone_dir = tmp_path / "clone"
    assert schemastore_pr.prepare("v0.2.0rc1", clone_dir) is False
    assert not clone_dir.exists()
    assert "v0.2.0rc1 is not a final release" in capsys.readouterr().out


def test_prepare_skips_when_only_comment_differs(
    schemastore_pr, upstream, source_schema, tmp_path, capsys
):
    source_schema.write_text('{"$comment": "0.2.0", "type": "object"}')
    assert schemastore_pr.prepare("v0.2.0", tmp_path / "clone") is False
    assert "already up to date" in capsys.readouterr().out


def test_prepare_fails_if_upstream_schema_is_missing(
    schemastore_pr, upstream, source_schema, tmp_path
):
    # commit the removal of partial-poe.json in upstream first
    with pytest.raises(SystemExit, match="src/schemas/json/partial-poe.json"):
        schemastore_pr.prepare("v0.2.0", tmp_path / "clone")


def test_prepare_cli_writes_output_and_summary(
    schemastore_pr, upstream, source_schema, tmp_path, monkeypatch
):
    monkeypatch.setenv("GITHUB_OUTPUT", str(output := tmp_path / "output"))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary := tmp_path / "summary"))
    clone_dir = str(tmp_path / "clone")
    schemastore_pr.main(["prepare", "--tag", "v0.2.0rc1", "--clone-dir", clone_dir])
    assert output.read_text() == "ready=false\n"
    assert "v0.2.0rc1 is not a final release" in summary.read_text()
```

`last_commit` is a small helper that runs the `git log` command in the comment.

- [ ] **Step 3: Run the tests to verify they fail**

Run: `poe test tests/test_schemastore_pr.py`
Expected: errors, because `scripts/schemastore_pr.py` doesn't exist.

- [ ] **Step 4: Implement the interface above**

- Check the tag before cloning. Clone with `--single-branch --branch master` and no `--depth`.
- Compare parsed JSON, not text. Copy the file with `shutil.copyfile`, so it lands byte for byte.
- Create `FORK_BRANCH` in the clone, and pass the commit identity and `commit.gpgsign=false` with `git -c`, so a local run ignores personal git config.

- [ ] **Step 5: Run the tests to verify they pass**

Run: `poe test tests/test_schemastore_pr.py`
Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add scripts/schemastore_pr.py tests/test_schemastore_pr.py
git commit -m "feat: prepare schemastore update from a release"
```

---

### Task 3: `publish` — push and show the link

**Files:**
- Modify: `scripts/schemastore_pr.py`
- Test: `tests/test_schemastore_pr.py`

**Interfaces:**
- Consumes: everything Task 2 produces.
- Produces:
  - `compare_url(tag: str) -> str`
  - `find_open_pr() -> str | None`: the PR's `html_url`, or `None` if there is none or the lookup fails
  - `publish(tag: str, clone_dir: Path, *, dry_run: bool = False) -> None`
  - CLI: `python scripts/schemastore_pr.py publish --tag TAG --clone-dir DIR [--dry-run]`

- [ ] **Step 1: Write the failing tests**

Add a `fork` fixture: a bare local repo, monkeypatched over `FORK_URL`. Tests that call `publish` monkeypatch `find_open_pr`, so nothing touches the network.

```python
def test_compare_url(schemastore_pr):
    url = urlsplit(schemastore_pr.compare_url("v0.2.0"))
    assert url.netloc == "github.com"
    assert url.path == (
        "/SchemaStore/schemastore/compare/master...nat-n:update-partial-poe"
    )
    query = parse_qs(url.query)
    assert query["quick_pull"] == ["1"]
    assert query["title"] == ["Update partial-poe.json for poethepoet v0.2.0"]
    body = query["body"][0]
    repo = "https://github.com/nat-n/poethepoet"
    assert f"{repo}/releases/tag/v0.2.0" in body
    assert f"{repo}/blob/v0.2.0/docs/_static/partial-poe.json" in body


def test_find_open_pr_returns_none_on_error(schemastore_pr, monkeypatch):
    def fail(*args, **kwargs):
        raise URLError("offline")

    monkeypatch.setattr(schemastore_pr, "urlopen", fail)
    assert schemastore_pr.find_open_pr() is None
```

Also write these, asserting exactly what is listed:
- `test_find_open_pr_returns_url`: `urlopen` returns `[{"html_url": "https://example.test/pr/1"}]`, and the result is that URL. With `[]`, the result is `None`.
- `test_publish_pushes_and_links`: after `prepare` and `publish`, the fork's `update-partial-poe` equals the clone's `HEAD`, and the output contains `compare_url("v0.2.0")`.
- `test_publish_links_existing_pr`: with `find_open_pr` returning a URL, the output contains that URL and the new title, but not `compare_url("v0.2.0")`.
- `test_publish_replaces_older_branch`: prepare and publish `v0.2.0`, change `source_schema`, then prepare and publish `v0.3.0` from a second clone. The fork branch equals the second clone's `HEAD`.
- `test_publish_dry_run_does_not_push`: the fork has no branches, and the output contains `compare_url("v0.2.0")`.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `poe test tests/test_schemastore_pr.py`
Expected: the new tests fail with `AttributeError`.

- [ ] **Step 3: Implement the interface above**

- Import `urlopen` by name, so the tests can replace it. Use a 10 second timeout, and send `GH_TOKEN` as a bearer token if it is set.
- Look up the PR at `https://api.github.com/repos/SchemaStore/schemastore/pulls?head=nat-n:update-partial-poe&state=open`.
- Push with `git push --force FORK_URL HEAD:refs/heads/update-partial-poe`.
- Summary with no open PR: `[Open the SchemaStore PR for vX.Y.Z](<compare url>)`. With one open: link to it, say it now contains vX.Y.Z, and give the new title to set by hand.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `poe test tests/test_schemastore_pr.py`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add scripts/schemastore_pr.py tests/test_schemastore_pr.py
git commit -m "feat: push schemastore branch and link a prefilled PR"
```

---

### Task 4: The release job

> **Changed after implementation:** the steps below now live in
> `.github/workflows/schemastore.yml`, called from `ci.yml`. See the spec.

**Files:**
- Modify: `.github/workflows/ci.yml` (add after `homebrew-publish`)

**Interfaces:**
- Consumes: the `prepare` and `publish` commands and the `ready` output.

- [ ] **Step 1: Add the job**

```yaml
  schemastore-branch:
    name: Prepare SchemaStore PR
    needs: [pypi-publish]
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@v7
        with:
          persist-credentials: false

      - uses: actions/setup-python@v7
        with:
          python-version: 3.13

      - name: Commit the new schema on top of SchemaStore
        id: prepare
        run: >-
          python scripts/schemastore_pr.py prepare
          --tag "$GITHUB_REF_NAME" --clone-dir "$RUNNER_TEMP/schemastore"

      - uses: actions/setup-node@v7
        if: steps.prepare.outputs.ready == 'true'
        with:
          node-version: 20

      - name: Run SchemaStore's checks
        if: steps.prepare.outputs.ready == 'true'
        run: |
          cd "$RUNNER_TEMP/schemastore"
          npm ci --ignore-scripts
          node ./cli.js check --schema-name=partial-poe.json
          node ./cli.js check --schema-name=pyproject.json

      # The deploy key is only exposed here, after npm dependencies have run
      - name: Push the branch and link the PR
        if: steps.prepare.outputs.ready == 'true'
        env:
          DEPLOY_KEY: ${{ secrets.SCHEMASTORE_DEPLOY_KEY }}
          GH_TOKEN: ${{ github.token }}
        run: |
          if [ -z "$DEPLOY_KEY" ]; then
            echo "::error::The SCHEMASTORE_DEPLOY_KEY secret is not set"
            exit 1
          fi
          umask 077
          key_file="$RUNNER_TEMP/deploy_key"
          hosts_file="$RUNNER_TEMP/known_hosts"
          printf '%s\n' "$DEPLOY_KEY" > "$key_file"
          gh api meta --jq '.ssh_keys[] | "github.com \(.)"' > "$hosts_file"
          export GIT_SSH_COMMAND="ssh -i $key_file -o IdentitiesOnly=yes -o UserKnownHostsFile=$hosts_file"
          python scripts/schemastore_pr.py publish \
            --tag "$GITHUB_REF_NAME" --clone-dir "$RUNNER_TEMP/schemastore"
```

- [ ] **Step 2: Lint the workflow**

Run: `uvx --from actionlint-py actionlint .github/workflows/ci.yml`
Expected: no errors in the new job. Leave any existing findings alone.

- [ ] **Step 3: Rehearse locally against the real SchemaStore**

`development` already has schema changes that v0.49.0 doesn't, so this takes the full path without pushing. In a scratch directory, run `prepare --tag v0.49.0`, then the three commands from "Run SchemaStore's checks", then `publish --tag v0.49.0 --dry-run`.

Expected: `prepare` commits one changed file, both checks pass, and the printed link has the right title and body. The link itself only opens a PR form once the branch exists on the fork.

- [ ] **Step 4: Run the full checks**

Run: `poe check`
Expected: pass.

- [ ] **Step 5: Commit**

```bash
git add .github/workflows/ci.yml
git commit -m "chore: prepare a schemastore PR after each release"
```

---

## After merging

The job first runs for real on the next release tag. Check that the summary shows the link and that the PR form is prefilled. If the job fails, the release isn't affected and the job can be re-run.
