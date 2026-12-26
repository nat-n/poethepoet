"""
Check that every TOML example in the bundled Agent Skill is valid poe config.

Agents copy these snippets verbatim, so a snippet that poe rejects is a bug in
the skill. Each ```toml block from SKILL.md and references/*.md is written to a
temporary project, loaded with PoeConfig, and every task is validated the same
way ``poe`` does on startup. Script call expressions and expr expressions are
also parsed, since poe only checks those when the task runs.

Snippets that are deliberately not loadable on their own (e.g. a block showing
alternative values for the same key) are listed in SKIPPED_SNIPPETS with the
reason, keyed by a substring that identifies the block.
"""

from __future__ import annotations

import json
import sys
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

if TYPE_CHECKING:
    from poethepoet.env.task_env import TaskEnv

SKILL_DIR = Path(__file__).parents[2] / "poethepoet" / "skills" / "poethepoet"
SKILL_FILES = [SKILL_DIR / "SKILL.md", *sorted((SKILL_DIR / "references").glob("*.md"))]

# (file name, substring unique to the block) -> reason the block is not loadable
SKIPPED_SNIPPETS: dict[tuple[str, str], str] = {
    ("creating-tasks.md", 'cmd = "ty check"'): (
        "shows two alternative definitions of the same task"
    ),
    ("creating-tasks.md", 'shell = "poe test && poe build"'): (
        "contrasts a wrong and a right definition of the same task"
    ),
    ("task-options.md", 'optional = ["local.env"]  # silently'): (
        "shows alternative forms of the envfile option"
    ),
    ("task-options.md", 'executor = "simple"   # run without'): (
        "shows alternative forms of the executor option"
    ),
    ("task-options.md", "ignore_fail = [1, 2]"): (
        "shows alternative forms of the ignore_fail option"
    ),
    ("task-packages.md", '[tool.poe]\ninclude_script = "poethepoet_tasks:tasks"'): (
        "needs the poethepoet-tasks package installed"
    ),
    ("task-packages.md", "exclude_tags=['black', 'task-style']"): (
        "needs the poethepoet-tasks package installed"
    ),
    ("task-packages.md", 'RUFF_CONFIG = "path/to/ruff.toml"'): (
        "needs the poethepoet-tasks package installed"
    ),
    ("task-packages.md", 'include_script = "tasks:tasks()"'): (
        "needs the tasks.py module shown alongside it"
    ),
    ("task-packages.md", 'include_script = "my_tasks:tasks"'): (
        "needs the my_tasks package shown alongside it"
    ),
    ("task-options.md", "# ❌ ${_stack} is still empty"): (
        "contrasts a wrong and a right form of the same option"
    ),
}

# Tasks that snippets commonly reference without defining. A stub is added for
# each one the snippet doesn't define itself, so references resolve.
STUB_TASK_NAMES = (
    "build",
    "build-backend",
    "build-frontend",
    "lint",
    "mypy",
    "pylint",
    "pytest",
    "test",
    "test-py310",
    "test-py311",
    "types",
    "_login",
    "_publish",
    "_stack-name",
)

# A task table with none of these keys only shows options for a task, so it is
# given placeholder content
TASK_TYPE_KEYS = {
    "cmd",
    "script",
    "shell",
    "expr",
    "ref",
    "sequence",
    "parallel",
    "switch",
}


def _extract_toml_blocks() -> list[tuple[str, int, str]]:
    """
    Return (file name, line number, content) for every ```toml block in the skill.
    """
    blocks = []
    for path in SKILL_FILES:
        lines = path.read_text(encoding="utf-8").splitlines()
        index = 0
        while index < len(lines):
            if lines[index].strip() == "```toml":
                start = index + 1
                end = start
                while lines[end].strip() != "```":
                    end += 1
                blocks.append((path.name, start + 1, "\n".join(lines[start:end])))
                index = end
            index += 1
    return blocks


TOML_BLOCKS = _extract_toml_blocks()


def _skip_reason(file_name: str, content: str) -> str | None:
    for (skip_file, marker), reason in SKIPPED_SNIPPETS.items():
        if skip_file == file_name and marker in content + "\n":
            return reason
    return None


def _defined_task_names(poe_table: dict[str, Any]) -> set[str]:
    names = set(poe_table.get("tasks", {}))
    for group in poe_table.get("groups", {}).values():
        names.update(group.get("tasks", {}))
    return names


def _build_project(content: str, project_dir: Path) -> None:
    """
    Write the poe config from the snippet into project_dir as poe_tasks.json.

    Fragments of a task definition are wrapped in a task, tasks that a snippet
    only shows options for get placeholder content, and stub tasks are added
    for commonly referenced task names that the snippet doesn't define.
    """
    parsed = tomllib.loads(content)

    if "tool" in parsed:
        poe_table = parsed["tool"].get("poe", {})
    elif "tasks" in parsed or "groups" in parsed:
        poe_table = parsed
    else:
        poe_table = {"tasks": {"snippet": parsed}}

    task_tables = [poe_table.get("tasks", {})] + [
        group.get("tasks", {}) for group in poe_table.get("groups", {}).values()
    ]
    for tasks in task_tables:
        for task_def in tasks.values():
            if isinstance(task_def, dict) and not TASK_TYPE_KEYS & set(task_def):
                task_def["cmd"] = "echo snippet"

    defined = _defined_task_names(poe_table)
    tasks = poe_table.setdefault("tasks", {})
    for name in STUB_TASK_NAMES:
        if name not in defined:
            tasks[name] = f"echo {name}"

    (project_dir / "poe_tasks.json").write_text(
        json.dumps(poe_table, indent=2), encoding="utf-8"
    )


def _arg_names(args_def: Any) -> set[str]:
    from poethepoet.task.args import ArgSpec

    if not args_def:
        return set()
    return {item["name"] for item in ArgSpec.normalize(args_def)}


def _check_python_content(
    spec: Any, parent_env: TaskEnv, inherited_args: set[str] = frozenset()
) -> None:
    """
    Parse script call expressions and expr content the way poe does at runtime.
    """
    from poethepoet.helpers.python import resolve_expression
    from poethepoet.helpers.script import parse_script_reference
    from poethepoet.task.expr import _get_import_names

    env = parent_env.clone()
    env.set("POE_CONF_DIR", str(spec.source.config_dir))
    env.apply_env_vars(spec.options.get("env"), spec.source.config_dir)
    arg_names = inherited_args | _arg_names(spec.options.get("args")) | {"_extra_args"}
    task_key = spec.task_type.__key__

    if task_key == "script" and ":" in spec.content:
        parse_script_reference(
            spec.content,
            dict.fromkeys(arg_names),
            allowed_vars={"sys", "os", "environ", "_dry_run"},
        )
    elif task_key == "expr":
        source, _ = spec.task_type._substitute_env_vars(spec.content.strip(), env)
        resolve_expression(
            source=source,
            arguments=arg_names,
            allowed_vars={
                "sys",
                "__env",
                *_get_import_names(spec.options.get("imports") or ()),
            },
        )
    elif task_key == "switch":
        _check_python_content(spec.control_task_spec, env, arg_names)
        for _, case_spec in spec.case_task_specs:
            _check_python_content(case_spec, env, arg_names)
    elif task_key in ("sequence", "parallel"):
        for subtask in spec.subtasks:
            _check_python_content(subtask, env, arg_names)


@pytest.mark.parametrize(
    ("file_name", "line", "content"),
    TOML_BLOCKS,
    ids=[f"{file_name}:{line}" for file_name, line, _ in TOML_BLOCKS],
)
def test_skill_toml_snippet_is_valid_poe_config(
    file_name: str, line: int, content: str, tmp_path: Path
):
    if reason := _skip_reason(file_name, content):
        pytest.skip(reason)

    _validate_snippet(content, tmp_path)


def _validate_snippet(content: str, project_dir: Path) -> None:
    from poethepoet.config import PoeConfig
    from poethepoet.env.task_env import TaskEnv
    from poethepoet.task.base import TaskSpecFactory

    _build_project(content, project_dir)

    config = PoeConfig(cwd=project_dir)
    config.load_sync(strict=True)
    # Resolve explicit env declarations deterministically. Snippets have no CLI
    # invocation or host env, and external envfiles/dependencies aren't evaluated.
    env = TaskEnv.create(config, base_env={}, cwd=project_dir)
    for partition in config.partitions():
        env.apply_env_vars(partition.get("env"), partition.config_dir)
    factory = TaskSpecFactory(config)
    for spec in factory.load_all():
        spec.validate(config, factory)
        _check_python_content(spec, env)


@pytest.mark.parametrize(
    ("content", "invalid_variable"),
    [
        pytest.param('expr = "len(_extra_args)"', None, id="expr-extra-args"),
        pytest.param(
            'script = "builtins:print(_extra_args)"', None, id="script-extra-args"
        ),
        pytest.param('script = "builtins:print(_dry_run)"', None, id="script-dry-run"),
        pytest.param('expr = "_value"', None, id="expr-declared-arg"),
        pytest.param(
            'script = "builtins:print(_value)"', None, id="script-declared-arg"
        ),
        pytest.param('expr = "missing_var"', "missing_var", id="expr-unknown-name"),
        pytest.param(
            'script = "builtins:print(missing_var)"',
            "missing_var",
            id="script-unknown-name",
        ),
        pytest.param('expr = "_dry_run"', "_dry_run", id="expr-has-no-dry-run"),
        pytest.param(
            'expr = "${UNSET:-missing_var}"', "missing_var", id="env-fallback"
        ),
    ],
)
def test_python_snippet_variable_scope(
    content: str, invalid_variable: str | None, tmp_path: Path
):
    from poethepoet.exceptions import ExpressionParseError

    snippet = '[tool.poe.tasks.example]\nargs = ["_value"]\n' + content
    if invalid_variable:
        with pytest.raises(ExpressionParseError, match=invalid_variable):
            _validate_snippet(snippet, tmp_path)
    else:
        _validate_snippet(snippet, tmp_path)


@pytest.mark.parametrize(
    "wrapper",
    [
        "sequence = [{{ {content} }}]",
        "parallel = [{{ {content} }}]",
        'control.expr = "1"\nswitch = [{{ case = "1", {content} }}]',
        'control = {{ {content} }}\nswitch = [{{ cmd = "echo ok" }}]',
        'control.expr = "1"\n'
        "switch = [{{ sequence = [{{ parallel = [{{ {content} }}] }}] }}]",
    ],
    ids=["sequence", "parallel", "case", "control", "deeply-nested"],
)
def test_nested_python_snippets_are_checked_with_inherited_args(
    wrapper: str, tmp_path: Path
):
    """
    Every traversal path must both reject unknown names and preserve parent args.
    """
    from poethepoet.exceptions import ExpressionParseError

    prefix = '[tool.poe.tasks.example]\nargs = ["_value"]\n'
    with pytest.raises(ExpressionParseError, match="missing_var"):
        _validate_snippet(
            prefix + wrapper.format(content='expr = "missing_var"'), tmp_path
        )
    _validate_snippet(
        prefix + wrapper.format(content='script = "builtins:print(_value)"'), tmp_path
    )


@pytest.mark.parametrize(
    "snippet",
    [
        '[tool.poe]\nenv.ENABLED = "yes"\n'
        '[tool.poe.tasks.example]\nexpr = "{expression}"',
        '[tool.poe.tasks.example]\nenv.ENABLED = "yes"\nexpr = "{expression}"',
        '[tool.poe.tasks.example]\nenv.ENABLED = "yes"\n'
        'sequence = [{{ expr = "{expression}" }}]',
        '[tool.poe.tasks.example]\nenv.ENABLED = "yes"\n'
        'parallel = [{{ expr = "{expression}" }}]',
        '[tool.poe.tasks.example]\nenv.ENABLED = "yes"\ncontrol.expr = "1"\n'
        'switch = [{{ case = "1", expr = "{expression}" }}]',
        '[tool.poe.tasks.example]\nenv.ENABLED = "yes"\n'
        'control.expr = "{expression}"\nswitch = [{{ cmd = "echo ok" }}]',
    ],
    ids=["project", "task", "sequence", "parallel", "case", "control"],
)
@pytest.mark.parametrize(
    ("expression", "invalid_variable"),
    [
        pytest.param("${ENABLED:+1}", None, id="valid-selected-branch"),
        pytest.param(
            "1${ENABLED:++missing_var}", "missing_var", id="invalid-selected-branch"
        ),
    ],
)
def test_python_snippet_uses_configured_env(
    snippet: str, expression: str, invalid_variable: str | None, tmp_path: Path
):
    """
    Validate the branch selected by configured env, including inherited values.
    """
    from poethepoet.exceptions import ExpressionParseError

    content = snippet.format(expression=expression)
    if invalid_variable:
        with pytest.raises(ExpressionParseError, match=invalid_variable):
            _validate_snippet(content, tmp_path)
    else:
        _validate_snippet(content, tmp_path)


def test_python_snippet_env_expansion_and_sibling_isolation(tmp_path: Path):
    """
    Task env overrides and defaults expand against parents without changing
    the environment of sibling or unrelated tasks.
    """
    _validate_snippet(
        """
[tool.poe]
env.ENABLED = "yes"

[tool.poe.tasks.sequence]
env.ENABLED = "${ENABLED}"
sequence = [
    { env.ENABLED = "", expr = "${ENABLED:+missing_var}" },
    { env.ENABLED = { default = "" }, expr = "${ENABLED:-missing_var}" },
]

[tool.poe.tasks.disabled]
env.ENABLED = ""
expr = "${ENABLED:+missing_var}"

[tool.poe.tasks.enabled]
expr = "${ENABLED:-missing_var}"
""",
        tmp_path,
    )


def test_python_snippet_does_not_inherit_host_env(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ENABLED", "yes")
    _validate_snippet(
        '[tool.poe.tasks.example]\nexpr = "1${ENABLED:++missing_var}"', tmp_path
    )


def test_skipped_snippets_each_match_one_block():
    """
    Stale or ambiguous skip entries would silently hide future snippets.
    """
    for (skip_file, marker), reason in SKIPPED_SNIPPETS.items():
        matches = [
            line
            for file_name, line, content in TOML_BLOCKS
            if file_name == skip_file and marker in content + "\n"
        ]
        assert len(matches) == 1, (
            f"Skip entry {(skip_file, marker)!r} ({reason}) should match exactly one "
            f"toml block, but matched lines {matches}"
        )


def _documented_config(file_name: str, marker: str) -> dict[str, Any]:
    """
    Select the actual example, so edits to its behavior are exercised by the test.
    """
    matches = [
        content
        for name, _, content in TOML_BLOCKS
        if name == file_name and marker in content
    ]
    assert len(matches) == 1, f"Expected one example matching {file_name}: {marker}"
    return tomllib.loads(matches[0])["tool"]["poe"]


def _record_command_args(task: dict[str, Any], executable: str) -> None:
    """
    Replace only the external executable; keep the example's argument expansion.
    """
    command, _, arguments = task["cmd"].partition(" ")
    assert command == executable
    task["cmd"] = (
        f"{json.dumps(sys.executable)} -c "
        '"import json, sys; print(json.dumps(sys.argv[1:]))" ' + arguments
    )


@pytest.mark.parametrize(
    ("cli_args", "expected_args"),
    [
        pytest.param([], [], id="no-marker"),
        pytest.param(["-m", "not slow"], ["-m", "not slow"], id="marker-with-spaces"),
    ],
)
def test_documented_marker_arg_reaches_pytest(
    cli_args, expected_args, tmp_path, run_poe
):
    config = _documented_config("SKILL.md", "[tool.poe.tasks.test]")
    _record_command_args(config["tasks"]["test"], "pytest")
    (tmp_path / "poe_tasks.json").write_text(json.dumps(config), encoding="utf-8")
    result = run_poe("-e", "simple", "test", *cli_args, cwd=tmp_path)
    assert result.code == 0, result.capture
    assert result.stderr == ""
    assert json.loads(result.stdout) == expected_args


def test_documented_uses_captures_script_return_value(tmp_path, run_poe):
    config = _documented_config("task-options.md", "[tool.poe.tasks._get-version]")
    _record_command_args(config["tasks"]["tag"], "git")
    (tmp_path / "version.py").write_text(
        'def get():\n    return "1.2.3"\n', encoding="utf-8"
    )
    (tmp_path / "poe_tasks.json").write_text(json.dumps(config), encoding="utf-8")
    result = run_poe("-e", "simple", "tag", cwd=tmp_path)
    assert result.code == 0, result.capture
    assert result.stderr == ""
    assert json.loads(result.stdout) == ["tag", "v1.2.3"]
