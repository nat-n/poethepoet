"""
Tests of behaviour that named arguments have in every type of task.
"""

import pytest


@pytest.mark.parametrize(
    "arg_options",
    ["", "positional = true,", "multiple = true,"],
    ids=["option", "positional", "multiple"],
)
def test_omitted_arg_unsets_inherited_variable(run_poe, temp_pyproject, arg_options):
    """
    An omitted arg without a default hides any variable of the same name that the task
    would otherwise inherit
    """
    project_path = temp_pyproject(f"""
        [tool.poe.tasks.show]
        cmd = "poe_test_echo target=${{TARGET:-unset}}"
        args = [{{ {arg_options} name = "TARGET" }}]

        [tool.poe.tasks.show-without-args]
        cmd = "poe_test_echo target=${{TARGET:-unset}}"
        """)
    result = run_poe("show", cwd=project_path, env={"TARGET": "inherited"})
    assert result.code == 0, result.capture
    assert result.stdout == "target=unset\n"

    result = run_poe("show-without-args", cwd=project_path, env={"TARGET": "inherited"})
    assert result.stdout == "target=inherited\n"


@pytest.mark.parametrize(
    ("cli_args", "env", "expected_region"),
    [
        ((), {}, "from-config"),
        ((), {"POE_TEST_REGION": "from-host"}, "from-host"),
        (("--region", "from-cli"), {"POE_TEST_REGION": "from-host"}, "from-cli"),
    ],
    ids=["config", "host", "cli"],
)
def test_arg_default_from_variable_with_default(
    run_poe, temp_pyproject, cli_args, env, expected_region
):
    project_path = temp_pyproject("""
        [tool.poe.tasks.deploy]
        cmd = "poe_test_echo ${region}"
        env.POE_TEST_REGION.default = "from-config"
        args = [{ name = "region", default = "${POE_TEST_REGION}" }]
        """)
    result = run_poe("deploy", *cli_args, cwd=project_path, env=env)
    assert result.code == 0, result.capture
    assert result.stdout == f"{expected_region}\n"


@pytest.mark.parametrize("arg_options", ["", "positional = true,"])
def test_multiple_arg_with_templated_default(run_poe, temp_pyproject, arg_options):
    """
    The default of an arg that accepts multiple values is a single value, even if it
    includes whitespace once resolved
    """
    project_path = temp_pyproject(f"""
        [tool.poe.tasks.check]
        expr = "dirs"
        args = [
          {{ {arg_options} name = "dirs", multiple = true, default = "${{DIRS:-src}}" }}
        ]
        """)
    result = run_poe("check", cwd=project_path)
    assert result.code == 0, result.capture
    assert result.stdout == "['src']\n"

    result = run_poe("check", cwd=project_path, env={"DIRS": "src tests"})
    assert result.code == 0, result.capture
    assert result.stdout == "['src tests']\n"


def test_abbreviated_option_is_rejected(run_poe, temp_pyproject):
    project_path = temp_pyproject("""
        [tool.poe.tasks.show]
        cmd = "poe_test_echo ${target}"
        args = ["target"]
        """)
    result = run_poe("show", "--targ", "x", cwd=project_path)
    assert result.code == 1
    assert "unrecognized arguments: --targ x" in result.capture
    assert result.stdout == ""
