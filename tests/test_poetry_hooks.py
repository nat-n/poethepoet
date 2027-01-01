from pathlib import Path

import pytest


def test_string_hook_forwards_fixed_and_runtime_arguments(temp_pyproject, run_poe):
    project = temp_pyproject("""
        [tool.poe]
        default_task_type = "shell"
        [tool.poe.poetry_hooks]
        pre_build = "_report 'fixed value'"
        [tool.poe.tasks._report]
        cmd = "poe_test_echo"
    """)
    result = run_poe("runtime", cwd=project, poetry_hook="pre_build")
    assert result.code == 0
    assert result.stdout == "fixed value runtime\n"


@pytest.mark.parametrize(
    ("target_args", "expected"),
    [("", "['one', 'two']"), ('args = [{name="extras", multiple=true}]', "[]")],
)
def test_hook_uses_normal_ref_argument_inheritance(
    temp_pyproject, run_poe, target_args, expected
):
    project = temp_pyproject(f"""
        [tool.poe.poetry_hooks.post_install]
        ref = "report"
        args = [{{name="extras", multiple=true}}]
        [tool.poe.tasks.report]
        expr = "extras"
        {target_args}
    """)
    result = run_poe("--extras", "one", "two", cwd=project, poetry_hook="post_install")
    assert result.code == 0
    assert result.stdout == expected + "\n"


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        ([], "['local', True]"),
        (["--output=explicit", "--quiet"], "['explicit', False]"),
    ],
)
def test_hook_defaults_and_boolean_flags(temp_pyproject, run_poe, arguments, expected):
    project = temp_pyproject("""
        [tool.poe.poetry_hooks.pre_build]
        ref = "report"
        env = {OUTPUT = "local", QUIET = "true"}
        args = [
            {name="output", default="${OUTPUT}"},
            {name="quiet", type="boolean", default="${QUIET}"}
        ]
        [tool.poe.tasks.report]
        expr = "[output, quiet]"
    """)
    result = run_poe(*arguments, cwd=project, poetry_hook="pre_build")
    assert result.code == 0
    assert result.stdout == expected + "\n"


def test_hook_runs_dependencies_and_inherits_environment(temp_pyproject, run_poe):
    project = temp_pyproject("""
        [tool.poe.poetry_hooks.pre_build]
        ref = "report"
        deps = ["prepare"]
        uses = {CAPTURED = "capture"}
        uses_env = ["environment"]
        env = {LOCAL = "local"}
        envfile = ".env"
        [tool.poe.tasks]
        prepare.cmd = "poe_test_echo prepare"
        capture.cmd = "poe_test_echo captured"
        environment.cmd = "poe_test_echo FROM_DEP=dependency"
        report.cmd = "poe_test_echo $CAPTURED $FROM_DEP $LOCAL $FROM_FILE"
    """)
    (project / ".env").write_text("FROM_FILE=file\n")
    result = run_poe(cwd=project, poetry_hook="pre_build")
    assert result.code == 0
    assert result.stdout == "prepare\ncaptured dependency local file\n"


@pytest.mark.parametrize(("ignore_fail", "expected"), [(False, 7), (True, 0)])
def test_hook_failure_policy(temp_pyproject, run_poe, ignore_fail, expected):
    project = temp_pyproject(f"""
        [tool.poe.poetry_hooks.pre_build]
        ref = "fail"
        ignore_fail = {str(ignore_fail).lower()}
        [tool.poe.tasks.fail]
        cmd = "poe_test_fail 0 7"
    """)
    result = run_poe(cwd=project, poetry_hook="pre_build")
    assert result.code == expected


def test_absent_hook_is_noop_and_hook_names_do_not_leak(temp_pyproject, run_poe):
    project = temp_pyproject("""
        [tool.poe.poetry_hooks]
        pre_build = "pre_build"
        [tool.poe.tasks]
        pre_build.cmd = "poe_test_echo user-task"
    """)
    assert run_poe(cwd=project, poetry_hook="post_build").code == 0
    result = run_poe(cwd=project, poetry_hook="pre_build")
    assert result.code == 0
    assert result.stdout == "user-task\n"
    help_result = run_poe("--help", cwd=project)
    assert "poetry_hooks." not in help_result.capture
    assert run_poe("poetry_hooks.pre_build", cwd=project).code == 1


@pytest.mark.parametrize(
    ("hook_options", "expected"),
    [("", "included"), ('cwd = "elsewhere"', "elsewhere")],
)
def test_hook_working_directory_for_included_task(
    temp_pyproject, run_poe, hook_options, expected
):
    project = temp_pyproject(f"""
        [tool.poe]
        include = [{{path = "included/tasks.toml", cwd = "included"}}]
        [tool.poe.poetry_hooks.pre_build]
        ref = "report"
        {hook_options}
    """)
    (project / "elsewhere").mkdir()
    (project / "included").mkdir()
    (project / "included" / "tasks.toml").write_text("""
        [tool.poe.tasks.report]
        imports = ["os"]
        expr = "os.path.basename(os.getcwd())"
    """)
    result = run_poe(cwd=project, poetry_hook="pre_build")
    assert result.code == 0
    assert result.stdout == f"{expected}\n"


@pytest.mark.parametrize(
    ("definition", "error"),
    [
        ('{cmd="echo nope"}', "A poetry hook must be a ref task"),
        ("{ref=123}", "Content for RefTask must be a str"),
        ('{ref="report", executor="simple"}', "cannot be set on a ref"),
        ('{ref="missing"}', "unknown task"),
        ('" "', "Ref task content must name a task to run"),
        ('''"report 'unclosed"''', "No closing quotation"),
    ],
)
def test_invalid_hooks_report_config_errors(temp_pyproject, run_poe, definition, error):
    project = temp_pyproject(f"""
        [tool.poe.poetry_hooks]
        pre_build = {definition}
        [tool.poe.tasks]
        report.cmd = "poe_test_echo"
    """)
    result = run_poe(cwd=project, poetry_hook="pre_build")
    assert result.code == 1
    assert error in result.capture


def test_only_the_selected_hook_is_validated(temp_pyproject, run_poe):
    project = temp_pyproject("""
        [tool.poe.poetry_hooks]
        pre_build = "report"
        pre_unknown_command = "missing"
        post_install = {cmd="not a ref"}
        [tool.poe.tasks.report]
        cmd = "poe_test_echo report"
    """)
    for result in (
        run_poe("report", cwd=project),
        run_poe(cwd=project, poetry_hook="pre_build"),
    ):
        assert result.code == 0
        assert result.stdout == "report\n"
    assert run_poe(cwd=project, poetry_hook="pre_unknown_command").code == 1
    assert run_poe(cwd=project, poetry_hook="post_install").code == 1


def test_hook_transforms_args_into_target_options(temp_pyproject, run_poe):
    project = temp_pyproject("""
        [tool.poe.poetry_hooks.pre_build]
        ref = "report '${output}' ${quiet}"
        args = [
            {name="output", default="local build"},
            {name="quiet", type="boolean", true_string="--silent"}
        ]
        [tool.poe.tasks.report]
        expr = "[destination, silent]"
        args = [{name="destination", positional=true}, {name="silent", type="boolean"}]
    """)
    result = run_poe("--quiet", cwd=project, poetry_hook="pre_build")
    assert result.code == 0
    assert result.stdout == "['local build', True]\n"


@pytest.mark.slow
def test_real_poetry_ignores_unmatched_hooks(run_poetry_2, temp_pyproject):
    project = temp_pyproject("""
        [tool.poetry]
        name = "unmatched-hooks"
        version = "0.1.0"
        description = ""
        authors = []
        [tool.poetry.dependencies]
        python = ">=3.11"
        [tool.poe]
        executor = "simple"
        [tool.poe.poetry_hooks]
        pre_version = "report"
        before_version = "missing"
        pre_unknown_command = "missing"
        post_install = {cmd="not a ref"}
        [tool.poe.tasks.report]
        expr = "'selected-hook'"
    """)
    result = run_poetry_2(["version", "--short"], cwd=project)
    assert result.code == 0, result
    assert "selected-hook\n" in result.stdout
    assert result.stdout.endswith("0.1.0\n")
    assert result.stderr == ""


@pytest.mark.slow
@pytest.mark.parametrize("runner", ["run_poetry_1", "run_poetry_2"])
@pytest.mark.parametrize("hook", ["pre_version", "post_version"])
def test_real_poetry_hook_receives_selected_arguments(
    request, runner, hook, temp_pyproject
):
    run_poetry = request.getfixturevalue(runner)
    project = temp_pyproject(f"""
        [tool.poetry]
        name = "hook-test"
        version = "0.1.0"
        description = ""
        authors = []
        [tool.poetry.dependencies]
        python = ">=3.11"
        [tool.poe]
        executor = "simple"
        [tool.poe.poetry_hooks.{hook}]
        ref = "report"
        args = [{{name="version", positional=true}}, {{name="dry-run", type="boolean"}}]
        [tool.poe.tasks.report]
        expr = "[version, dry_run]"
    """)
    result = run_poetry(["version", "1.2.3", "--dry-run"], cwd=project)
    assert result.code == 0, result
    assert "['1.2.3', True]\n" in result.stdout
    assert "Bumping version" in result.stdout
    assert (
        result.stdout.index("['1.2.3'") < result.stdout.index("Bumping version")
    ) == (hook == "pre_version")


@pytest.mark.slow
@pytest.mark.parametrize("hook", ["pre_version", "post_version"])
def test_real_poetry_hook_failure_stops_command(run_poetry_2, hook, temp_pyproject):
    import tomllib

    project = temp_pyproject(f"""
        [tool.poetry]
        name = "hook-failure"
        version = "0.1.0"
        description = ""
        authors = []
        [tool.poetry.dependencies]
        python = ">=3.11"
        [tool.poe]
        executor = "simple"
        [tool.poe.poetry_hooks]
        {hook} = "fail"
        [tool.poe.tasks.fail]
        cmd = "python -c 'import sys; sys.exit(7)'"
    """)
    result = run_poetry_2(["version", "1.2.3"], cwd=project)
    assert result.code == 7, result
    assert "Cancelling command due to failed hook task" in result.stdout
    version = tomllib.loads((project / "pyproject.toml").read_text())["tool"]["poetry"][
        "version"
    ]
    assert version == ("0.1.0" if hook == "pre_version" else "1.2.3")


@pytest.mark.slow
@pytest.mark.parametrize("runner", ["run_poetry_1", "run_poetry_2"])
def test_real_poetry_skips_empty_hooks_with_a_warning(request, runner, temp_pyproject):
    run_poetry = request.getfixturevalue(runner)
    project = temp_pyproject("""
        [tool.poetry]
        name = "empty-hooks"
        version = "0.1.0"
        description = ""
        authors = []
        [tool.poetry.dependencies]
        python = ">=3.11"
        [tool.poe]
        executor = "simple"
        [tool.poe.poetry_hooks]
        pre_version = ""
        post_version = " "
    """)
    result = run_poetry(["version", "--short"], cwd=project)
    assert result.code == 0, result
    assert result.stdout == "0.1.0\n"
    assert "Warning: Skipping empty poetry hook 'pre_version'\n" in result.stderr
    assert "Warning: Skipping empty poetry hook 'post_version'\n" in result.stderr

    result = run_poetry(["version", "--quiet"], cwd=project)
    assert result.code == 0, result
    assert "Skipping empty" not in result.stdout + result.stderr


@pytest.mark.slow
def test_real_poetry_error_is_reported_when_post_hook_also_fails(
    run_poetry_2, temp_pyproject
):
    project = temp_pyproject("""
        [tool.poetry]
        name = "hook-failure"
        version = "0.1.0"
        description = ""
        authors = []
        [tool.poetry.dependencies]
        python = ">=3.11"
        [tool.poe]
        executor = "simple"
        [tool.poe.poetry_hooks]
        post_version = "fail"
        [tool.poe.tasks.fail]
        cmd = "python -c 'import sys; sys.exit(7)'"
    """)
    result = run_poetry_2(["version", "not-a-version"], cwd=project)
    assert result.code == 1, result
    assert "Hook task failed after the command had already failed" in result.stdout
    assert "Invalid PEP 440 version: 'not-a-version'" in result.stdout + result.stderr


@pytest.mark.slow
@pytest.mark.parametrize(
    ("arguments", "multiple", "expected"),
    [
        ([], True, "[[], False]"),
        (["-Edocs", "--extras=tests", "--no-root"], True, "[['docs', 'tests'], True]"),
        (["--extras=docs tests"], True, "[['docs', 'tests'], False]"),
        (["-Edocs"], False, None),
    ],
)
def test_real_install_hook_filters_args_and_reports_mapping_errors(
    run_poetry_2, temp_pyproject, arguments, multiple, expected
):
    project = temp_pyproject(f"""
        [tool.poetry]
        name = "hook-install"
        version = "0.1.0"
        description = ""
        authors = []
        package-mode = false
        [tool.poetry.dependencies]
        python = ">=3.11"
        [tool.poetry.extras]
        docs = []
        tests = []
        [tool.poe]
        executor = "simple"
        [tool.poe.poetry_hooks.pre_install]
        ref = "report"
        args = [
            {{name="extras", multiple={str(multiple).lower()}}},
            {{name="skip_root", options=["--no-root"], type="boolean"}}
        ]
        [tool.poe.tasks.report]
        expr = "[extras, skip_root]"
    """)
    result = run_poetry_2(["install", "--dry-run", *arguments], cwd=project)
    if expected is not None:
        assert result.code == 0, result
        assert expected + "\n" in result.stdout
    else:
        assert result.code == 1, result
        assert "must declare multiple" in result.stdout
        assert "Cancelling command due to failed hook task" in result.stdout
        assert "Traceback" not in result.stderr


@pytest.mark.slow
@pytest.mark.parametrize("runner", ["run_poetry_1", "run_poetry_2"])
def test_real_poetry_hooks_do_not_run_for_invalid_command(
    request, runner, temp_pyproject
):
    run_poetry = request.getfixturevalue(runner)
    project = temp_pyproject("""
        [tool.poetry]
        name = "hook-invalid"
        version = "0.1.0"
        description = ""
        authors = []
        [tool.poetry.dependencies]
        python = ">=3.11"
        [tool.poe]
        executor = "simple"
        [tool.poe.poetry_hooks]
        pre_version = "report"
        post_version = "report"
        [tool.poe.tasks.report]
        expr = "'hook was run'"
    """)
    result = run_poetry(["version", "1.2.3", "--bogus", "--dry-run"], cwd=project)
    assert result.code == 1, result
    assert "hook was run" not in result.stdout
    assert 'The option "--bogus" does not exist' in result.stderr


@pytest.mark.slow
def test_real_poetry_hook_for_poe_command_with_task_options(
    run_poetry_2, temp_pyproject
):
    project = temp_pyproject("""
        [tool.poetry]
        name = "hook-poe"
        version = "0.1.0"
        description = ""
        authors = []
        [tool.poetry.dependencies]
        python = ">=3.11"
        [tool.poe]
        executor = "simple"
        [tool.poe.poetry_hooks]
        pre_poe_greet = "report"
        [tool.poe.tasks.report]
        expr = "'hook was run'"
        [tool.poe.tasks.greet]
        args = ["name"]
        expr = "name"
    """)
    result = run_poetry_2(["poe", "greet", "--name=nat"], cwd=project)
    assert result.code == 0, result
    assert "hook was run\n" in result.stdout
    assert result.stdout.endswith("nat\n")


@pytest.mark.slow
@pytest.mark.parametrize(
    ("command", "expected"),
    [
        (["poe", "greet"], ["task in current", "hook in current"]),
        (["version"], ["hook in current"]),
    ],
    ids=["poe_command", "poetry_command"],
)
def test_real_poetry_plugin_ignores_project_dir_env_var(
    run_poetry_2, temp_pyproject, command, expected
):
    project = temp_pyproject("""
        [tool.poetry]
        name = "env-var-test"
        version = "0.1.0"
        description = ""
        authors = []
        [tool.poetry.dependencies]
        python = ">=3.11"
        [tool.poe]
        executor = "simple"
        env = {PROJECT = "current"}
        [tool.poe.poetry_hooks]
        post_poe_greet = "report"
        post_version = "report"
        [tool.poe.tasks.greet]
        expr = "'task in ' + ${PROJECT}"
        [tool.poe.tasks.report]
        expr = "'hook in ' + ${PROJECT}"
    """)
    other_project = project / "other"
    other_project.mkdir()
    (other_project / "pyproject.toml").write_text("""
        [tool.poe]
        env = {PROJECT = "other"}
        [tool.poe.tasks]
        unrelated = "poe_test_echo unrelated"
    """)
    result = run_poetry_2(
        command, cwd=project, env={"POE_PROJECT_DIR": str(other_project)}
    )
    assert result.code == 0, result
    lines = result.stdout.splitlines()
    assert [line for line in lines if line.startswith(("task", "hook"))] == expected


@pytest.mark.slow
@pytest.mark.parametrize("runner", ["run_poetry_1", "run_poetry_2"])
@pytest.mark.parametrize(
    ("command", "expected"),
    [
        (["version", "--short"], ["x:lib", "0.1.0", "x:lib"]),
        (["poe", "show"], ["x:lib"]),
    ],
    ids=["hooks", "poe_command"],
)
def test_real_poetry_applies_included_env_once(
    request, runner, temp_pyproject, command, expected
):
    run_poetry = request.getfixturevalue(runner)
    project = temp_pyproject("""
        [tool.poetry]
        name = "included-env"
        version = "0.1.0"
        description = ""
        authors = []
        [tool.poetry.dependencies]
        python = ">=3.11"
        [tool.poe]
        executor = "simple"
        include = "included.toml"
        [tool.poe.poetry_hooks]
        pre_version = "show"
        post_version = "show"
    """)
    (project / "included.toml").write_text("""
        [tool.poe]
        env = {LIBS = "${LIBS}:lib"}
        [tool.poe.tasks.show]
        expr = "${LIBS}"
    """)
    result = run_poetry(command, cwd=project, env={"LIBS": "x"})
    assert result.code == 0, result
    lines = result.stdout.splitlines()
    assert [line for line in lines if not line.startswith("Poe =>")] == expected


@pytest.mark.slow
@pytest.mark.parametrize(
    ("executor", "expected"),
    [
        ("", "poetry"),
        ('executor = "auto"', "poetry"),
        ('executor = {type = "auto"}', "poetry"),
        ('executor = "simple"', "simple"),
    ],
    ids=["unset", "auto", "auto_table", "simple"],
)
def test_real_poetry_plugin_defaults_to_poetry_executor(
    run_poetry_2, temp_pyproject, executor, expected
):
    # Before poetry.lock exists nothing here identifies a poetry project, so elsewhere
    # auto would pick uv if it's available
    project = temp_pyproject(f"""
        [build-system]
        requires = ["hatchling"]
        build-backend = "hatchling.build"
        [project]
        name = "executor-test"
        version = "0.1.0"
        requires-python = ">=3.11"
        [tool.poe]
        {executor}
        [tool.poe.tasks.show]
        expr = "os.environ.get('POE_ACTIVE')"
        imports = ["os"]
    """)
    (project / "uv.lock").touch()
    result = run_poetry_2(["poe", "show"], cwd=project)
    assert result.stdout.splitlines()[-1:] == [expected], result


@pytest.mark.slow
@pytest.mark.parametrize("runner", ["run_poetry_1", "run_poetry_2"])
@pytest.mark.parametrize("create", [True, False])
def test_real_poetry_task_creates_missing_virtualenv(
    request, runner, temp_pyproject, create
):
    """
    Poetry creates the virtualenv if necessary, as for `poetry run`, unless configured
    not to. Otherwise a task like `poetry install` would install to poetry's python.
    """
    run_poetry = request.getfixturevalue(runner)
    project = temp_pyproject("""
        [tool.poetry]
        name = "virtualenv-test"
        version = "0.1.0"
        description = ""
        authors = []
        [tool.poetry.dependencies]
        python = ">=3.11"
        [tool.poe.tasks.show]
        expr = "sys.prefix"
        imports = ["sys"]
    """)
    (project / "poetry.toml").write_text(f"""
        [virtualenvs]
        in-project = true
        create = {str(create).lower()}
    """)
    # Poetry would use an active environment instead of creating one
    result = run_poetry(
        ["poe", "show"], cwd=project, env={"VIRTUAL_ENV": None, "CONDA_PREFIX": None}
    )
    assert result.code == 0, result
    venv_path = (project / ".venv").resolve()
    assert venv_path.is_dir() == create
    task_prefix = Path(result.stdout.splitlines()[-1]).resolve()
    assert (task_prefix == venv_path) == create
