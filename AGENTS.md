# Agent Guide

Poe the Poet is a task runner for Python projects that integrates with poetry and uv.

## Set up your environment first (do this before running anything)

This repo is a **Poetry** project, and the package it builds *is* poethepoet
itself. Two distinct installs are in play — keep them straight:

1. **Sync the project venv** — this is where tests and checks actually execute:
   ```bash
   poetry sync
   ```
   It installs the project plus the **locked** dev dependencies (ruff, mypy,
   pytest, …) at their pinned versions. Those pins are load-bearing:
   formatting and schema-generation output differ across tool versions, so
   anything installed another way produces drift and false failures.

2. **Ensure a released `poe` is installed globally**, as a stable task runner —
   *separate* from the in-development Poe in the project venv. Install it only
   if it isn't already available:
   ```bash
   command -v poe >/dev/null || pipx install poethepoet
   ```
   You are editing poethepoet, so don't drive your own checks with the code
   under test. Run from the repo root, this global `poe` reads the project's
   `[tool.poe.tasks]` and executes each task **inside the Poetry venv** (its
   auto/poetry executor), so checks still run against the locked deps.

3. **List the tasks** as your first step of exploration:
   ```bash
   poe          # shows every task with its description
   ```

**If a tool ever seems "missing," the fix is `poetry sync` — never `pip
install` into the system Python.** Ad-hoc installs pull unpinned versions and
silently corrupt formatting/schema results.

## Use poe tasks

This project uses poethepoet to manage development tasks. After the setup above, run everything through poe tasks — `poe check`, `poe test`, `poe lint`, `poe types`, `poe format`.

Run `poe` to see available tasks and their descriptions.


```bash
poe check             # run all quality checks (style, types, lint, tests) - this takes a while.
poe test              # run full test suite
poe test-quick        # skip slow/flaky tests
poe format            # auto-format code (ruff format + ruff fixes)
poe lint              # ruff linting only
poe types             # mypy type checking
```

**Tip:** cmd tasks (like test or test-quick) pass extra args to the underlying command, so you can run specific tests:
```bash
poe test tests/test_script_tasks.py -k "test_running"
poe test-quick -x  # stop on first failure
```

### Testing

Run tests with:

```sh
poe test [extra pytest arguments]
```

Reference tests/README.md for instructions on how to write, run, and debug tests in this project.

## Key Patterns

**Task types** use a metaclass registry (`task/base.py:MetaPoeTask`). Each task type:
- Inherits from `PoeTask`
- Sets `__key__` and `__content_type__` class attributes
- Implements `_handle_run()` for execution logic

**Executors** follow the same pattern (`executor/base.py:MetaPoeExecutor`).

**Config loading** is async-first. See `config/config.py:PoeConfig`.

**Type hints** are used throughout. Circular imports are avoided with `TYPE_CHECKING` guards.

**Lazy imports** are used strategically with the goal of reducing latency, since this is a CLI app. Note the distinction: imports only needed for type annotations belong in a `TYPE_CHECKING` block (with `from __future__ import annotations` at the top of the module), not as lazy runtime imports inside functions.

## Where to Look

| To do this...                     | Look here                          |
|-----------------------------------|------------------------------------|
| Add a new task type               | `task/base.py`, then `task/*.py`   |
| Add a new executor                | `executor/base.py`                 |
| Modify CLI behavior               | `ui.py`, `app.py`                  |
| Change config parsing             | `config/config.py`                 |
| Add environment variable handling | `env/manager.py`                   |
| Fix shell completion              | `completion/`                      |
| Edit the bundled Agent Skill      | `poethepoet/skills/poethepoet/`    |

## Bundled Agent Skill

This project ships an Agent Skill at `poethepoet/skills/poethepoet/` that teaches AI coding assistants how to use poe. End-users install it via `poe _install_skill`, which copies the tree into a detected `.claude/skills/`, `.codex/skills/`, etc. (see `poethepoet/skills/install.py`).

- **Skill content**: `SKILL.md` + `references/*.md` (task-types, task-options, args-reference, creating-tasks, task-packages).
- **Pinned version**: `poethepoet/skills/poethepoet/version.txt` and the version that `SKILL.md` targets always match the package version (`tests/test_version.py` checks `version.txt`). `poe bump-version` updates them all.
- **Snippet tests**: `tests/skills/test_skill_snippets.py` loads every TOML example in the skill as real config, so an example must load on its own or be listed in `SKIPPED_SNIPPETS` with a reason.
- **Evals**: `tests/skills/evals.json` (corpus) and `tests/skills/run_evals.py` (runner). The runner copies the skill into a fixture project's `.claude/skills/` and shells out to `claude -p`, so it exercises the real discovery path. Run via `poe eval-skill`.

When you change poe's behaviour, syntax, or user-facing semantics, check whether the skill's reference docs still describe it correctly — drift here causes downstream agents to hedge or generate broken configs. If you spot a gap while working on the skill, the canonical answer is in the installed source (`poethepoet/task/*.py`) and the published docs (https://poethepoet.natn.io); verify before paraphrasing.

## Test Fixtures

Tests use fixture projects in `tests/fixtures/*_project/`. The `run_poe` fixture is the main way to invoke poe in tests, or `run_poe_subprocess` if necessary - see `tests/conftest.py`.

## Branching

- Branch from `development` for features/bugfixes
- Branch from `main` only for docs or hotfixes

## Commit messages

PRs are squash-merged, so only PR titles and squash commit messages need to
follow this style. Commits on a PR branch can be more verbose.

- **Subject**: Conventional Commits, `type: summary` (`feat`, `fix`, `refactor`,
  `chore`, `docs`, `test`), with an optional scope like `fix(cmd):` and `!` for
  breaking changes (`feat!:`). Lowercase after the colon, imperative, describing
  the user-facing change rather than the implementation, no trailing period. At
  most 72 characters including the ` (#N)` that GitHub appends.
- **Body**: hard-wrapped at 72 columns.
  - Open with 1–3 sentences of plain prose on the main change. For a breaking
    change, say what changed and how to get the old behaviour back.
  - Side changes go in a single `Also ...` sentence, or under `Also:` as terse
    `-` bullets (lowercase start, no trailing full stops).
  - End with issue references like `fixes #123`, and keep `Co-authored-by:`
    trailers for human contributors.
  - A longer explanation can go at the bottom, but only when something is
    really worth explaining. Usually nothing is.
- **Leave out**: markdown headings, Why/What/Testing sections, file lists, test
  results, commands run, and the story of how a bug was found.

Example:

```
test: clean up .venv redirect files and isolate uv tests (#433)

virtualenv>=21 writes a PEP 832 .venv redirect file next to new
environments in folders with a pyproject.toml, so the use_virtualenv
fixture left untracked .venv files in the simple_project and
venv_project fixtures. The fixture now removes them on teardown.

Also:
- unset ambient UV_* env vars in uv executor tests, so warnings from
  local uv config (e.g. the deprecated UV_NATIVE_TLS) don't break
  stderr assertions
- rename the uv_cache_env fixture to uv_test_env
```

## Development process

- The user docs are in the repo and good source of context on how the product is meant to work.
- When writing tests, observe and replicate local testing style.
- When introducing new patterns or making any kind of contribution to architecture present the plan for operator review before making change to code.
- Don't bump the package version in feature or bugfix PRs. Releases usually batch several PRs, and the version is bumped then with `poe bump-version`.

### Code style

- Don't use single character variable names
- Do use the walrus operator whenever applicable
- docstrings must always use three lines minimum: opening `"""` alone on its own line, content, closing `"""` alone on its own line — never `"""text"""` on one line
- Use **relative imports** for everything inside the `poethepoet` package — `from ..task.base import PoeTask`, not `from poethepoet.task.base import PoeTask`. Applies to top-level, `TYPE_CHECKING`, and lazy-inside-function imports alike. Sole exception: `poethepoet/__main__.py` keeps `from poethepoet import main` so it works whether invoked via `python -m poethepoet` or as a direct script.
- This is a CLI, so be mindful of performance concerns
- `poe lint` and `poe types` must pass
- `poe format` should be run to ensure correct formatting
- `PoeOptions` fields use class-attribute docstrings (PEP 257-style) placed immediately after the annotation. These are extracted by `PoeOptions.description_for_field()` and consumed by the JSON Schema generator, so every field on a `PoeOptions` subclass should have one — the description backfill tests catch gaps. Example:
  ```python
  class TaskOptions(PoeOptions):
      cwd: str | None = None
      """
      Working directory the task runs in. Relative to the project root unless absolute.
      """
  ```
- We aggressively validate inputs and handle edge cases to avoid ever raising unhandled errors that are not instances of PoeException with a helpful message.

### Schema/runtime validation parity

Runtime validation and the generated JSON Schema (`poethepoet/schema/`) are kept in parity by `tests/schema/test_invalid_corpus.py` ("if the runtime rejects it, the schema should too"). When you add or change validation in `PoeOptions.validate()`, `_task_validations`, or `PoeOptions.parse`:

- prefer expressing simple constraints (pattern, min/max, length, item count, etc.) via `Annotated[T, Metadata(...)]` on the field — `PoeOptions.parse` enforces these at runtime AND the schema generator picks them up from the same annotation, so parity is automatic. Reserve bespoke `validate()` overrides for cross-field rules or constraints that don't fit `Metadata`.
- when bespoke validation is needed, update the matching `__schema_fragment__` (or generator logic) to encode the same constraint
- add a fixture to `tests/schema/fixtures/invalid/` with a `# expected_error:` header so the parity test pins the new case
- check `tests/schema/test_mutation.py` for intentional structural gaps before assuming any mismatch is a bug

## Development tasks

- This project uses poe tasks to manage project tasks. Always check if there is an applicable poe task for a common action, e.g. running servers, tests or other quality checks.

## Agent behavior

- If you see something, say something. Always report potential bugs if you spot them, especially in new code.
