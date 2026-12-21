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
