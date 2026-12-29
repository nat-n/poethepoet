"""
Tests of how help is rendered for a given set of tasks, independent of any config.
"""

from io import StringIO
from textwrap import dedent

import pytest

from poethepoet.io import PoeIO


def render_help(*cli_args, **help_content):
    """
    Return the help output for the given CLI args and content, without the padding at
    the end of lines
    """
    # Importing this while pytest collects tests would enable colors in all output from
    # poe on GitHub Actions, see poethepoet.io.guess_ansi_support
    from poethepoet.ui import PoeUi

    output = StringIO()
    ui = PoeUi(io=PoeIO(output=output, error=output, make_default=False))
    ui.parse_args(("--no-ansi", *cli_args))
    ui.print_help(**help_content)
    return "\n".join(line.rstrip() for line in output.getvalue().split("\n"))


def test_help_lists_tasks_with_aligned_args():
    tasks = {
        "build": (
            "Build it",
            [
                (("--target", "-t"), "What to build", "[default: all]"),
                (("--clean",), "", ""),
                (("files",), "Files to build\nor directories", ""),
            ],
            None,
        ),
        "lint": ("Check the code\nand the docs", [], None),
        "deploy": ("", [], None),
    }
    assert render_help("-q", tasks=tasks) == dedent(
        """\
        Configured tasks:
          build                 Build it
            --target, -t        What to build [default: all]
            --clean
            files               Files to build
                                or directories
          lint                  Check the code
                                and the docs
          deploy

        """
    )


@pytest.mark.parametrize(
    ("long_name", "args", "expected_width"),
    [
        pytest.param("lint", [], 20, id="minimum"),
        pytest.param("x" * 25, [], 25, id="longest_task_name"),
        pytest.param(
            "lint", [(("--" + "x" * 20, "-x"), "", "")], 28, id="longest_arg_options"
        ),
        pytest.param("x" * 35, [], 30, id="maximum"),
    ],
)
def test_help_column_width_fits_content_within_limits(long_name, args, expected_width):
    tasks = {long_name: ("", args, None), "other": ("Other task", [], None)}
    assert f"\n  {'other'.ljust(expected_width)}  Other task\n" in render_help(
        "-q", tasks=tasks
    )


def test_help_lists_grouped_tasks_under_headings():
    tasks = {
        "test": ("Run tests", [(("--fast",), "Skip slow tests", "")], "quality"),
        "up": ("Start services", [], "docker"),
        "lint": ("Check the code", [], "quality"),
        "build": ("Build it", [], None),
    }
    groups = {"quality": "Quality checks"}
    assert render_help("-q", tasks=tasks, groups=groups) == dedent(
        """\
        Configured tasks:
          build                 Build it

         docker
          up                    Start services

         Quality checks
          test                  Run tests
              --fast              Skip slow tests
          lint                  Check the code

        """
    )


def test_help_with_only_grouped_tasks_has_no_gap_before_first_group():
    tasks = {"up": ("Start services", [], "docker")}
    assert render_help("-q", tasks=tasks) == dedent(
        """\
        Configured tasks:
         docker
          up                    Start services

        """
    )


def test_help_without_tasks():
    assert render_help("-q", tasks={}) == "NO TASKS CONFIGURED\n\n"


@pytest.mark.parametrize(
    ("cli_args", "expected_sections"),
    [
        ((), ["Poe the Poet", "Result:", "Usage:", "Global options:", "Configured"]),
        (("-q",), ["Result:", "Configured"]),
        (("-qq",), ["Result:"]),
        (("-qqq",), []),
        (
            ("-qq", "--help"),
            ["Poe the Poet", "Result:", "Usage:", "Global options:", "Configured"],
        ),
    ],
    ids=["default", "q", "qq", "qqq", "help_ignores_quiet"],
)
def test_help_sections_shown_by_verbosity(cli_args, expected_sections):
    help_output = render_help(
        *cli_args, tasks={"build": ("Build it", [], None)}, info="No task specified."
    )
    sections = ("Poe the Poet", "Result:", "Usage:", "Global options:", "Configured")
    assert [
        section for section in sections if f"\n{section}" in f"\n{help_output}"
    ] == expected_sections
