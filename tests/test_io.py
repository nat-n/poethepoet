import io

import pytest

from poethepoet.io import PoeIO, safe_print
from poethepoet.scripts import rm


@pytest.mark.parametrize("errors", ["strict", "surrogateescape"])
def test_output_escapes_characters_the_stream_cannot_encode(errors):
    # e.g. stdout redirected to a file on Windows, which uses the ANSI code page
    buffer = io.BytesIO()
    stream = io.TextIOWrapper(buffer, encoding="cp1252", errors=errors, newline="")
    poe_io = PoeIO(output=stream, error=stream, ansi=False, make_default=False)

    poe_io.write_out("Say hi \U0001f680 \u0142 \u00e9")
    poe_io.write_err("Oops \U0001f680")

    assert buffer.getvalue().decode("cp1252") == (
        "Say hi \\U0001f680 \\u0142 \u00e9\nOops \\U0001f680\n"
    )


@pytest.fixture
def capture_cp1252_stdout(monkeypatch):
    """
    Replace sys.stdout with a cp1252 stream, and return a function to read its content.
    Must be called from the test body, because pytest resets sys.stdout after setup.
    """

    def capture_cp1252_stdout():
        buffer = io.BytesIO()
        stream = io.TextIOWrapper(buffer, encoding="cp1252", newline="")
        monkeypatch.setattr("sys.stdout", stream)
        return lambda: buffer.getvalue().decode("cp1252")

    return capture_cp1252_stdout


@pytest.fixture
def unencodable_project(tmp_path):
    tmp_path.joinpath("pyproject.toml").write_text(
        """
        [tool.poe.tasks."zażółć"]
        cmd = "echo 1"

        [tool.poe.tasks.greet]
        cmd = "echo 2"
        help = "Say hi 🚀"
        args = [{ name = "who", help = "Whom 🚀" }, { name = "last", help = "Last" }]

        [tool.poe.tasks.other]
        cmd = "echo 3"
        help = "Other"
        """,
        encoding="utf-8",
    )
    return tmp_path


def test_safe_print_defaults_to_current_stdout(capture_cp1252_stdout):
    read_stdout = capture_cp1252_stdout()
    safe_print("Say hi \U0001f680", end="!")
    assert read_stdout() == "Say hi \\U0001f680!"


def test_list_tasks_with_unencodable_name(
    run_poe_main, capture_cp1252_stdout, unencodable_project
):
    read_stdout = capture_cp1252_stdout()
    run_poe_main("_list_tasks", str(unencodable_project))
    assert read_stdout().splitlines()[0] == "za\\u017c\u00f3\\u0142\\u0107 greet other"


def test_zsh_describe_tasks_with_unencodable_help(
    run_poe_main, capture_cp1252_stdout, unencodable_project
):
    read_stdout = capture_cp1252_stdout()
    run_poe_main("_zsh_describe_tasks", str(unencodable_project))
    assert read_stdout().splitlines()[:3] == [
        "za\\u017c\u00f3\\u0142\\u0107: ",
        "greet:Say hi \\U0001f680",
        "other:Other",
    ]


def test_describe_task_args_with_unencodable_help(
    run_poe_main, capture_cp1252_stdout, unencodable_project
):
    read_stdout = capture_cp1252_stdout()
    run_poe_main("_describe_task_args", "greet", str(unencodable_project))
    assert read_stdout().splitlines()[:2] == [
        "--who\tstring\tWhom \\U0001f680\t_",
        "--last\tstring\tLast\t_",
    ]


@pytest.mark.parametrize("shell", ["bash", "fish", "powershell", "zsh"])
def test_completion_scripts_are_ascii(run_poe_main, shell):
    # So that they can be written to a file with any legacy code page
    result = run_poe_main(f"_{shell}_completion")
    assert result.stdout
    assert result.stdout.isascii()


def test_rm_with_unencodable_path(capture_cp1252_stdout, tmp_path):
    read_stdout = capture_cp1252_stdout()
    target = tmp_path / "\U0001f680.txt"
    target.touch()

    rm("*.txt", cwd=str(tmp_path), verbosity=1)

    assert not target.exists()
    assert "\\U0001f680.txt" in read_stdout()


def test_print_warning_once_is_scoped_to_the_io_tree():
    stream = io.StringIO()
    root_io = PoeIO(output=stream, error=stream, ansi=False, make_default=False)
    task_io = PoeIO(parent=root_io, new_warning_scope=True, make_default=False)
    subtask_io = PoeIO(parent=task_io, make_default=False)

    task_io.print_warning_once("key", "first")
    subtask_io.print_warning_once("key", "repeated")
    subtask_io.print_warning_once("other", "second")
    PoeIO(
        parent=root_io, new_warning_scope=True, make_default=False
    ).print_warning_once("key", "next run")

    assert stream.getvalue() == ("Warning: first\nWarning: second\nWarning: next run\n")


def test_print_warning_once_does_not_record_suppressed_warnings():
    stream = io.StringIO()
    root_io = PoeIO(output=stream, error=stream, ansi=False, make_default=False)
    quiet_io = PoeIO(parent=root_io, baseline_verbosity=-2, make_default=False)

    quiet_io.print_warning_once("key", "hidden")
    root_io.print_warning_once("key", "shown")

    assert stream.getvalue() == "Warning: shown\n"
