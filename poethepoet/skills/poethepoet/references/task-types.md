# Task Types Reference

## cmd — Shell Command (Default)

Runs a command as a subprocess without a shell. Supports `${VAR}` parameter expansion and glob patterns.

Use when: running any CLI tool. This is the right default for most tasks.

To run a task from a subproject, don't write `cmd = "poe -C sub check"`. Use a `ref` with `project` instead (see `## ref`).

```toml
[tool.poe.tasks]
test = "pytest --cov=src"                       # string shorthand — defaults to cmd
lint = { cmd = "ruff check .", help = "Lint" }  # inline table form

[tool.poe.tasks.build]
cmd = "poetry build"
help = "Build distribution packages"
```

**Parameter expansion** (bash-like operators):

```toml
# Default value if VAR is unset:
tables = "aws dynamodb list-tables --region ${AWS_REGION:-us-east-1}"

# Alternate value if VAR is set:
debug_flag = "server ${DEBUG:+--debug}"
```

**Glob expansion**: Patterns like `*.py`, `**/*.txt` are expanded via Python's `pathlib.Path.glob` (so wildcards also match dotfiles), relative to the task's working directory.

- `empty_glob = "null"` — treat no-match as empty string (like shell nullglob)
- `empty_glob = "fail"` — fail the task if pattern matches nothing
- `empty_glob = "pass"` — pass pattern through unchanged (default)

**Extra args**: Free args (after `--`) are auto-appended. Use `$POE_EXTRA_ARGS` for explicit placement:

```toml
cmd = "pytest $POE_EXTRA_ARGS --cov=src"  # extra args before --cov, not after
```

---

## script — Python Function

Calls a Python callable in the project's virtual environment. Supports sync and async functions.

Use when: the task needs Python logic, type-safe argument handling, or async operations.

```toml
[tool.poe.tasks.serve]
script = "myapp:run"                             # calls myapp.run()
help = "Start the development server"

[tool.poe.tasks.deploy]
script = "my_pkg.deploy:run(env, dry_run=True)"  # with inline args

[tool.poe.tasks.http-server]
script = "http.server"                           # runs module's __main__
```

When the call expression names a **module** (no `:` or `()`), poe runs `python -m <module>` and any declared args are re-emitted on `sys.argv` (with defaults applied) — useful for delegating to existing CLI modules. Callable script and `expr` tasks see the same `sys.argv` (details in `args-reference.md`). With a callable form, declared args are passed as kwargs (no parens) or by reference in the call (with parens). See `args-reference.md` for the full table.

**With task args** (passed as keyword args when no parentheses):

```toml
[tool.poe.tasks.deploy]
script = "deploy:main"
help = "Deploy to an environment"
args = [
  { name = "env", positional = true, choices = ["staging", "production"] },
  { name = "dry_run", type = "boolean", options = ["--dry-run"] }
]
```

**Private args in call expression**:

```toml
script = "deploy:main(_env, dry_run=_dry_run)"
args = [
  { name = "_env", positional = true },
  { name = "_dry_run", type = "boolean", options = ["--dry-run"] }
]
```

**Options**:

- `print_result = true` — print return value to stdout (callable form only; rejected on module form, since `python -m` has no return value)
- Async functions are automatically run with `asyncio.run()`

---

## shell — Shell Script

Runs a full shell script via the configured interpreter. Task args are accessible as environment variables.

Note: only **public** args reach a shell task. Private `_`-prefixed args are deliberately not exported to the environment, so a shell task can't see them — use a `script` or `expr` task if you need to consume a private arg.

Use when: you need shell features — pipes, conditionals, loops, process substitution. Otherwise, prefer `cmd`.

```toml
[tool.poe.tasks.stats]
shell = """
echo "Python files: $(find . -name '*.py' | wc -l)"
echo "Test coverage: $(pytest --co -q 2>/dev/null | tail -1)"
"""
help = "Show project statistics"
```

**Interpreter options** (task-level or global):

```toml
# Task-level:
[tool.poe.tasks.install-win]
shell = "Invoke-WebRequest https://example.com -OutFile pkg.zip"
interpreter = "pwsh"

# Global default:
[tool.poe]
shell_interpreter = "bash"
```

Valid values: `posix` (default — tries sh, bash, zsh), `sh`, `bash`, `zsh`, `fish`, `pwsh`, `powershell`, `python`

---

## sequence — Run Tasks in Order

Executes tasks sequentially; stops on first failure by default. The shorthand is a plain array.

Use when: tasks must run in a specific order (lint → test, build → deploy).

```toml
[tool.poe.tasks]
check = ["lint", "types", "test"]   # shorthand: array of task refs

[tool.poe.tasks.release]
sequence = ["test", "build", "_publish"]
help = "Test, build, and publish"
```

**Mixed inline tasks** (using array of tables):

```toml
[[tool.poe.tasks.check.sequence]]
cmd = "ruff check ."

[[tool.poe.tasks.check.sequence]]
script = "validate:schema"

[[tool.poe.tasks.check.sequence]]
ref = "test"
```

Tasks defined inline within a `sequence` or `parallel` may **not** declare `args`, `deps`, `uses`, or `uses_env` (config error). To use `deps`/`uses`/`uses_env`, put them on a named task and reference it.

**ignore_fail options**:

- `true` — continue on failure; return 0 if all other tasks succeed
- `"return_zero"` — always return 0 regardless of failures
- `"return_non_zero"` — continue but return non-zero if any task failed

**Forwarding extra args to subtasks**:

```toml
[tool.poe.tasks.check]
sequence = ["lint $POE_EXTRA_ARGS", "test $POE_EXTRA_ARGS"]
```

---

## parallel — Run Tasks Concurrently

Runs all tasks at the same time; output is streamed by default with task-name prefixes in distinct colors.

Use when: tasks are independent and can benefit from concurrency (linting, type checking, tests).

```toml
[tool.poe.tasks.check]
parallel = ["mypy", "pylint", "pytest"]
help = "Run all checks in parallel"
```

**Output prefix customization**:

```toml
[tool.poe.tasks.check]
parallel = ["lint", "test"]
prefix_template = "{color_start}[{prefix}]{color_end} "
prefix_max = 12
```

Available tags: `{name}`, `{index}`, `{color_start}`, `{color_end}`

Set `prefix_stderr = true` to also prefix each line of stderr (off by default, so stderr stays attached to the terminal and unbuffered), or pass a string such as `prefix_stderr = "err:{name}"` to use a different stderr prefix (a suffix can be cut off by `prefix_max`). When enabled, stderr keeps the same color as stdout and respects `prefix_max`/`prefix_template`; an empty string or `true` with `prefix = false` leaves stderr unprefixed. Subtasks with `capture_stdout` set do not get their stderr prefixed, and `output_mode = "buffer"` holds back stderr too when `prefix_stderr` is on.

**output_mode**: by default each subtask's output is streamed line-by-line as it arrives, so lines from different tasks interleave. Set `output_mode = "buffer"` to hold each subtask's stdout and print it as one contiguous block when that subtask finishes:

```toml
[tool.poe.tasks.check]
parallel = ["test-py310", "test-py311"]
output_mode = "buffer"
```

**Redirect a subtask to a file**: when one subtask is much noisier than the others then it might be desirable to set `capture_stdout` on it to send its output to a file instead of the prefixed console stream, keeping the interleaved output of other subtasks readable:

```toml
[tool.poe.tasks.checks]
parallel = [
  "lint",
  { cmd = "pytest", capture_stdout = "pytest.log" },
]
```

**ignore_fail**: same options as sequence.

**Nested composition**: sequences can contain parallel tasks and vice versa:

```toml
[tool.poe.tasks.ci]
sequence = [
  { parallel = ["lint", "types"] },   # run checks in parallel first
  "test"                               # then run tests
]
```

---

## ref — Reference Another Task

Calls another task by name, optionally with extra args. Supports parameter expansion including `:-` and `:+` operators. This is the default item type inside sequence/parallel arrays.

Use when: composing tasks inside sequences or parallel blocks with specific args, or aliasing a task with conditional arguments.

```toml
[tool.poe.tasks.ci]
sequence = [
  { ref = "lint" },
  { ref = "test --cov" },      # pass extra args to the referenced task
  { ref = "build" }
]

# Conditional args via expansion:
[tool.poe.tasks.deploy]
ref = "build ${_target:-production}"
args = [{ name = "_target", positional = true, default = "" }]
```

### Tasks in another project (monorepos)

Add `project` (a directory or config file path, relative to the project root, supporting `${VAR}` templating) to run the referenced task from another poe project, with that project's own config, executor/venv and `env`. This replaces `cmd = "poe -C <dir> <task>"`.

```toml
[tool.poe.tasks.check-project]
args    = [{ name = "package", positional = true, required = true }]
project = "packages/${package}"
ref     = "check"
help    = "Run a package's check task"
```

`poe check-project api -- --strict` passes `--strict` to the package's task. The subproject's `env` wins over the caller's; a var declared there as `{ default = "…" }` can be overridden by the caller. `project` can't be combined with `cwd`. For the inline `{ ref, project }` form and fan-out over several packages, see "Monorepos" in `creating-tasks.md`.

---

## Poetry command hooks

With Poe installed as a Poetry plugin, configure `pre_<command>` or
`post_<command>` hooks under `tool.poe.poetry_hooks`. A string names the task to run:

```toml
[tool.poe.poetry_hooks]
pre_build = "compile-assets"         # package up to date assets in every build
post_install = "install-git-hooks"   # set up git hooks for new contributors

[tool.poe.tasks]
compile-assets = "npm run build"
install-git-hooks = "pre-commit install"
```

Use a table to set normal ref options, including `args`, `env`, and `deps`:

```toml
[tool.poe.poetry_hooks.post_install]
ref = "_report-install"
args = [{ name = "extras", multiple = true }]

[tool.poe.tasks._report-install]
expr = "extras"
```

Here, `poetry install -E docs` or `poetry install --extras docs` gives the
expression `extras = ["docs"]`.

Declare `args` on the **hook** to select matching Poetry options. Only explicitly
supplied values are forwarded; omitted values use hook defaults, not Poetry's.
Without `args`, nothing is forwarded. Use `options` to map a different name,
`multiple` for lists, and `type = "boolean"` for flags.

---

## switch — Conditional Execution

Runs different sub-tasks based on a control value. The control task runs first; its output selects the branch.

Use when: the steps to run differ by platform, environment, or argument value. If you are about to write `case "$ARG" in …` or `if [ "$ARG" = … ]` in a `shell` task, this is the task type you want.

```toml
[tool.poe.tasks.install]
help = "Install platform-specific dependencies"
control.expr = "sys.platform"

  [[tool.poe.tasks.install.switch]]
  case = "win32"
  cmd = "install_windows.bat"

  [[tool.poe.tasks.install.switch]]
  case = ["darwin", "linux"]
  cmd = "bash install_unix.sh"

  [[tool.poe.tasks.install.switch]]
  # no case = default branch
  shell = "echo 'Unsupported platform'"
```

**Switch on an arg, with multi-step cases and shared setup**:

```toml
[tool.poe.tasks.stack-init]
help = "Create the stack for a project and stage"
# ✅ Reference the arg by bare variable name, which gives its typed value
control.expr = "_project"
deps = ["_login"]
uses = { _stack = "_stack-name --family \"${_family}\" --stage ${_stage}" }
cwd = "deploy/${_project}"
args = [
  { name = "_project", options = ["--project"], required = true, choices = ["app", "shared"], help = "Project to deploy" },
  { name = "_stage", options = ["--stage"], required = true, choices = ["dev", "prod"], help = "Target stage" },
  { name = "_family", options = ["--family"], default = "", help = "Stack family (app only)" },
]

  [[tool.poe.tasks.stack-init.switch]]
  case = "app"
  sequence = [
    { cmd = "pulumi stack init ${_stack}" },
    { cmd = "pulumi config set family ${_family}" },
  ]

  [[tool.poe.tasks.stack-init.switch]]
  case = "shared"
  cmd = "pulumi stack init ${_stack}"
```

What this shows:

- **A case is a whole task of any type.** When a branch needs several steps, make the case an inline `sequence` (or `parallel`), not a `shell` script.
- **Options on the switch are shared by every case.** `args`, `deps`, `uses`, `uses_env`, `env` and `cwd` are declared once on the switch. The `deps` and `uses` tasks run once, before the control, and `${_stack}` is available in whichever case is selected.
- **`choices` already rejects unknown values**, so no default case is needed here.

**default option**: `"pass"` (succeed silently with no match) or `"fail"` (fail if no case matched). Default is `"fail"`.

**Constraints**:

- Control task type must be `expr`, `cmd`, or `script`.
- Matching is by string comparison: the control output is `str()`-ed and compared against each `case` value (also `str()`-ed).
- `args` declared on the switch task propagate automatically to the control task **and** every case task. Cases may **not** redeclare `args`, `uses`, `uses_env`, or `deps`.
- A switch's stdout is the selected case's stdout. The control's output is consumed to pick the case and is never printed or captured, so a private switch task is a clean way to compute a value with branches for another task's `uses`.

**Branching on a private (`_`-prefixed) arg**: in an `expr` control, reference it by **bare variable name**, as for a public arg:

```toml
[tool.poe.tasks.deploy]
control.expr = "_target"          # ✅ bare variable — works for both public and private args
args = [{ name = "_target", positional = true, choices = ["dev", "prod"] }]

  [[tool.poe.tasks.deploy.switch]]
  case = "dev"
  cmd = "deploy --env dev"

  [[tool.poe.tasks.deploy.switch]]
  case = "prod"
  cmd = "deploy --env prod"
```

---

## expr — Python Expression

Evaluates a Python expression and prints the result to stdout.

Use when: outputting computed values, platform checks, file counts, or lightweight validation.

> **Common misconception — `${VAR}` is NOT textual substitution.** It is tempting to assume `${STAGE}` gets pasted into the Python source so that `expr = "${STAGE}"` becomes the bare name `staging` and raises `NameError` (so you'd need to "quote it" as `expr = "'${STAGE}'"`). **This is wrong.** `${VAR}` is rewritten to an *attribute reference* on an injected class — internally `${STAGE}` becomes `__env.STAGE`, which evaluates to the string value at runtime. Compare:
>
> - ✅ `expr = "${STAGE}"` → Python source becomes `__env.STAGE` → yields the string value (e.g. `"staging"`).
> - ❌ `expr = "'${STAGE}'"` → Python source becomes `'__env.STAGE'` → yields the **literal string** `"__env.STAGE"` (NOT the value of `STAGE`). The "defensive" outer quotes actively break the expression.
>
> To call a method on the value, do **not** wrap it: `expr = "${STAGE}.upper()"` → `__env.STAGE.upper()` → yields `"STAGING"`. (Writing `"'${STAGE}'.upper()"` would call `.upper()` on the literal string `"__env.STAGE"` and return `"__ENV.STAGE"` — broken.)

**Referencing declared args.** A declared arg (public or private `_`) is in scope as a **bare Python variable** under its declared name, with its declared type. The canonical form is `expr = "AWS_REGION"`, not `expr = "${AWS_REGION}"`.

> The `${AWS_REGION}` form is the arg's string form rather than its typed value: `'2'` rather than `2`, and `''` for a false boolean or an unset arg (the bare name gives `False` / `None`).

**Unset env vars.** An unset `${VAR}` is an empty string, so `expr = "${VIRTUAL_ENV}.endswith('.venv')"` gives `False` when no venv is active.

See `args-reference.md` for the full per-task-type table.

```toml
[tool.poe.tasks.platform]
expr = "sys.platform"
help = "Print the current platform"

[tool.poe.tasks.count-hidden]
expr = "len(list(pathlib.Path('.').glob('.*')))"
imports = ["pathlib"]
help = "Count hidden files in the project root"
```

**With assert** (fail if result is falsey):

```toml
[tool.poe.tasks.check-venv]
expr = "${VIRTUAL_ENV}.endswith('.venv')"
assert = true
help = "Verify the correct virtualenv is active"
```

**Options**:

- `imports` — list of modules to import before evaluating
- `assert = true` — fail task if result is falsey
- `sys` is always available; Python builtins are available
