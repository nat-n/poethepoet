import os
import sys

import pytest

from poethepoet.app import PoeThePoet


def test_customize_program_name(run_poe, projects):
    result = run_poe(program_name="boop")
    assert "Usage:\n  boop [global options] task" in result.capture
    assert result.stdout == ""
    assert result.stderr == ""


def test_bad_args_doc_with_custom_program_name(run_poe, projects):
    result = run_poe("async-task", "--fail", program_name="boop", project="scripts")
    assert result.stdout == ""
    assert result.stderr == ""
    assert result.capture == (
        "usage: boop async-task [--a A] [--b B]\n"
        "boop async-task: error: unrecognized arguments: --fail\n"
        "Error: Invalid arguments for task 'async-task'\n"
    )


def test_customize_config_name(run_poe, projects):
    result = run_poe("hello", config_name="tasks.toml", project="custom_config")
    assert result.capture == "Poe => poe_test_echo hello from tasks.toml\n"
    assert result.stdout == "hello from tasks.toml\n"
    assert result.stderr == ""


def test_customize_config_name_with_json(run_poe, projects):
    result = run_poe("hello", config_name="tasks.json", project="custom_config")
    assert result.capture == "Poe => poe_test_echo hello from tasks.json\n"
    assert result.stdout == "hello from tasks.json\n"
    assert result.stderr == ""

    result = run_poe(
        "-C",
        str(projects["custom_config"]),
        "hello",
        config_name="tasks.json",
    )
    assert result.capture == "Poe => poe_test_echo hello from tasks.json\n"
    assert result.stdout == "hello from tasks.json\n"
    assert result.stderr == ""


@pytest.mark.parametrize("other_is_missing", [False, True])
@pytest.mark.parametrize(
    ("broken", "other"), [("stdout", "stderr"), ("stderr", "stdout")]
)
def test_broken_pipe_only_silences_the_broken_stream(
    monkeypatch, tmp_path, broken, other, other_is_missing
):
    """
    Poe can run within another program, e.g. as a poetry plugin, which can still write
    to stderr after stdout is closed. Either is None if poe is started with it closed.
    """

    async def write_to_broken_pipe():
        print("lost", file=getattr(sys, broken), flush=True)

    poe = PoeThePoet(cwd=tmp_path)
    read_fd, write_fd = os.pipe()
    os.close(read_fd)
    other_path = tmp_path / "other"
    with open(write_fd, "w") as broken_stream, open(other_path, "w") as other_stream:
        monkeypatch.setattr(sys, broken, broken_stream)
        monkeypatch.setattr(sys, other, None if other_is_missing else other_stream)
        assert poe._invoke(write_to_broken_pipe()) == 141
        print("ignored", file=broken_stream, flush=True)
        print("still works", file=other_stream, flush=True)

    assert other_path.read_text() == "still works\n"
