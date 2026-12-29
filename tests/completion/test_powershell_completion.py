"""
Tests for PowerShell shell completion.

These tests load the generated script into a real PowerShell process, and ask it to
complete command lines via TabExpansion2, which is what runs when you press tab. Only
the poe command is mocked: it's replaced by a function that returns canned output, and
records how it was called.

Starting PowerShell is slow, so one process is shared by all the tests in this module.
"""

import json
import shutil
import subprocess
from threading import Timer

import pytest

from poethepoet.completion.powershell import get_powershell_completion_script

POWERSHELL = shutil.which("pwsh") or shutil.which("powershell")

DRIVER_SCRIPT = """
param([string]$CompletionScript)

. $CompletionScript

function global:poe {
    $global:PoeCalls += $args -join ' '
    if ($global:PoeOutput -eq 'throw') { throw 'poe failed' }
    $global:PoeOutput.($args[0])
}

while ($null -ne ($line = [Console]::In.ReadLine())) {
    $request = $line | ConvertFrom-Json
    $global:PoeOutput = $request.poe_output
    $global:PoeCalls = @()
    Set-Location $request.cwd
    $result = TabExpansion2 $request.command $request.command.Length
    ConvertTo-Json -Compress -Depth 3 @{
        texts = @($result.CompletionMatches | ForEach-Object { $_.CompletionText })
        names = @($result.CompletionMatches | ForEach-Object { $_.ListItemText })
        types = @($result.CompletionMatches | ForEach-Object { "$($_.ResultType)" })
        tooltips = @($result.CompletionMatches | ForEach-Object { $_.ToolTip })
        poe_calls = $global:PoeCalls
    }
}
"""

POE_OUTPUT = {
    "_list_tasks": "greet echo docker:build",
    "_describe_task_args": [
        "--greeting,-g\tstring\tThe greeting\t_",
        "--flavor,-f\tstring\t \tvanilla chocolate",
        "--upper,-u\tboolean\tShout it\t_",
        "size\tpositional\tServing size\tsmall large",
        "file\tpositional\tFile to read\t_",
    ],
}


@pytest.fixture(scope="module")
def powershell(tmp_path_factory):
    """
    A PowerShell process that has loaded the completion script, and responds to
    requests to complete a command line.
    """
    if not POWERSHELL:
        pytest.skip("PowerShell not available")

    tmp_path = tmp_path_factory.mktemp("powershell")
    completion_script = tmp_path / "completion.ps1"
    completion_script.write_text(get_powershell_completion_script())
    driver_script = tmp_path / "driver.ps1"
    driver_script.write_text(DRIVER_SCRIPT)

    with subprocess.Popen(
        (
            *(POWERSHELL, "-NoProfile", "-NonInteractive"),
            *("-ExecutionPolicy", "Bypass"),
            *("-File", str(driver_script), str(completion_script)),
        ),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    ) as process:
        yield process
        process.stdin.close()


@pytest.fixture
def complete(powershell, tmp_path):
    """
    Complete the given command line with the cursor at the end of it.
    """

    def complete(command, poe_output=POE_OUTPUT, cwd=tmp_path):
        request = {"command": command, "poe_output": poe_output, "cwd": str(cwd)}
        timeout = Timer(30, powershell.kill)
        timeout.start()
        try:
            powershell.stdin.write(json.dumps(request) + "\n")
            powershell.stdin.flush()
            return json.loads(powershell.stdout.readline())
        finally:
            timeout.cancel()

    return complete


def test_powershell_completion(run_poe_main):
    result = run_poe_main("_powershell_completion", "mypoe")
    assert result.stderr == ""
    assert "Register-ArgumentCompleter -CommandName mypoe -Native" in result.stdout
    assert "& mypoe _list_tasks" in result.stdout
    assert "& mypoe _describe_task_args" in result.stdout
    assert "& poe " not in result.stdout


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        # Tasks
        ("poe ", ["greet", "echo", "docker:build"]),
        ("poe g", ["greet"]),
        ("poe docker:b", ["docker:build"]),
        ("poe nope", []),
        ("poe -v ", ["greet", "echo", "docker:build"]),
        ("poe -e simple g", ["greet"]),
        ("poe --executor=simple g", ["greet"]),
        ("poe -- g", ["greet"]),
        # Values of global options
        ("poe -e ", ["auto", "poetry", "simple", "uv", "virtualenv"]),
        ("poe --executor v", ["virtualenv"]),
        ("poe --executor=s", ["--executor=simple"]),
        # Task options
        ("poe greet --", ["--greeting", "--flavor", "--upper"]),
        ("poe greet --f", ["--flavor"]),
        ("poe -v greet --u", ["--upper"]),
        # Values of task options
        ("poe greet --flavor ", ["vanilla", "chocolate"]),
        ("poe greet -f v", ["vanilla"]),
        ("poe greet --flavor=", ["--flavor=vanilla", "--flavor=chocolate"]),
        ("poe greet --flavor=v", ["--flavor=vanilla"]),
        ("poe greet --greeting ", []),
        # Positional arguments
        ("poe greet ", ["small", "large"]),
        ("poe greet s", ["small"]),
        ("poe greet --upper ", ["small", "large"]),
        ("poe greet --greeting hi ", ["small", "large"]),
        ("poe greet --greeting=hi l", ["large"]),
    ],
)
def test_completions(complete, command, expected):
    assert complete(command)["texts"] == expected


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("poe greet -g hi -", ["--flavor", "-f", "--upper", "-u"]),
        ("poe greet --greeting=hi -", ["--flavor", "-f", "--upper", "-u"]),
        ("poe greet -u -f vanilla -", ["--greeting", "-g"]),
    ],
)
def test_used_task_options_are_not_offered_again(complete, command, expected):
    assert complete(command)["texts"] == expected


@pytest.mark.parametrize(
    ("used", "excluded", "offered"),
    [
        ("", [], ["-h", "--help", "--version", "-C", "--directory", "-X", "--ansi"]),
        ("-d", ["-d", "--dry-run"], ["-v", "-C"]),
        ("--dry-run", ["-d", "--dry-run"], ["-v", "-C"]),
        ("-C /path", ["-C", "--directory"], ["-v"]),
        ("--directory=/path", ["-C", "--directory"], ["-v"]),
        ("-v", ["-q", "--quiet"], ["-v", "--verbose"]),
        ("--quiet", ["-v", "--verbose"], ["-q", "--quiet"]),
        ("-X key=value", [], ["-X", "--executor-opt"]),
        ("--ansi", ["--ansi", "--no-ansi"], ["-v"]),
        ("--no-ansi", ["--ansi", "--no-ansi"], ["-v"]),
        ("-v -d", ["-q", "--quiet", "-d", "--dry-run"], ["-v", "-C"]),
    ],
)
def test_global_options(complete, used, excluded, offered):
    options = complete(f"poe {used} -")["texts"]
    assert "--root" not in options
    assert not set(excluded) & set(options)
    assert set(offered) <= set(options)


def test_global_options_do_not_leak_into_task_options(complete):
    """
    Options after the task belong to it, even if poe has an option with the same name.
    """
    poe_output = {
        "_describe_task_args": [
            "--env,-e\tstring\tEnv\tdev prod",
            "--config,-C\tstring\tConfig\tbase custom",
            "--verbose,-v\tboolean\tVerbose\t_",
        ]
    }
    assert complete("poe task -e ", poe_output)["texts"] == ["dev", "prod"]
    assert complete("poe task -C ", poe_output)["texts"] == ["base", "custom"]
    assert complete("poe -v task --v", poe_output)["texts"] == ["--verbose"]
    result = complete("poe task -C /path -", poe_output)
    assert result["poe_calls"] == ["_describe_task_args task"]


@pytest.mark.parametrize(
    ("command", "expected_call"),
    [
        ("poe ", "_list_tasks"),
        ("poe -C /some/path ", "_list_tasks /some/path"),
        ("poe --directory /some/path ", "_list_tasks /some/path"),
        ("poe --directory=/some/path ", "_list_tasks /some/path"),
        ("poe -e simple -C /some/path ", "_list_tasks /some/path"),
        ("poe greet -", "_describe_task_args greet"),
        ("poe docker:build -", "_describe_task_args docker:build"),
        ("poe -v -C /some/path greet -", "_describe_task_args greet /some/path"),
    ],
)
def test_poe_calls(complete, command, expected_call):
    assert complete(command)["poe_calls"] == [expected_call]


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("poe greet -- ", ["dir", "file.txt"]),
        ("poe greet --upper -- f", ["file.txt"]),
        ("poe greet small ", ["dir", "file.txt"]),
        ("poe greet small f", ["file.txt"]),
        ("poe greet --upper small ", ["dir", "file.txt"]),
        ("poe greet --greeting hi small ", ["dir", "file.txt"]),
        ("poe -C ", ["dir"]),
        ("poe -C d", ["dir"]),
        ("poe --directory=", ["dir"]),
    ],
)
def test_path_completions(complete, tmp_path, command, expected):
    (tmp_path / "dir").mkdir()
    (tmp_path / "file.txt").touch()
    assert complete(command)["names"] == expected


def test_no_options_offered_after_separator(complete):
    assert complete("poe greet -- --")["texts"] == []


@pytest.mark.parametrize("poe_output", ["throw", {}])
def test_poe_failure(complete, poe_output):
    for command in ("poe ", "poe greet ", "poe greet -"):
        assert complete(command, poe_output)["texts"] == []


def test_completion_details(complete):
    tasks = complete("poe g")
    assert (tasks["types"], tasks["tooltips"]) == (["Command"], ["Task: greet"])
    options = complete("poe greet --")
    assert options["types"] == ["ParameterName"] * 3
    assert options["tooltips"] == ["The greeting", "Option: --flavor", "Shout it"]
    values = complete("poe greet -f v")
    assert values["types"] == ["ParameterValue"]
