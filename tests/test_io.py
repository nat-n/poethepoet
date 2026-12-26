import io

import pytest

from poethepoet.io import PoeIO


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
