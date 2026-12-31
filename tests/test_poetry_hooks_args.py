import pytest


@pytest.fixture
def select_hook_args():
    """
    Exercise Cleo parsing when the optional plugin dependencies are installed.
    """
    pytest.importorskip("poetry.console.application")
    from cleo.io.inputs.argument import Argument
    from cleo.io.inputs.argv_input import ArgvInput
    from cleo.io.inputs.definition import Definition
    from cleo.io.inputs.option import Option
    from cleo.io.io import IO
    from cleo.io.outputs.buffered_output import BufferedOutput

    from poethepoet.plugin import _get_hook_args

    definition = Definition(
        [
            Argument("command"),
            Argument("version", required=False, default="cleo-version"),
            Argument("packages", required=False, is_list=True),
            Option("extras", "E", flag=False, is_list=True),
            Option("with", flag=False, is_list=True),
            Option("config-settings", "c", flag=False, is_list=True),
            Option("output", "o", flag=False, default="dist"),
            Option("quiet", "q", flag=True),
        ]
    )

    def select(tokens, args):
        cli_input = ArgvInput(["poetry", "install", *tokens])
        cli_input.bind(definition)
        cli_input.validate()
        return _get_hook_args(IO(cli_input, BufferedOutput(), BufferedOutput()), args)

    return select


@pytest.mark.parametrize("tokens", [["-E", "one"], ["--extras=one"], ["-Eone"]])
def test_aliases_select_long_option_argument(select_hook_args, tokens):
    args = [
        {"name": "short", "options": ["-E"], "multiple": True},
        {"name": "extras", "multiple": True},
    ]
    assert select_hook_args(tokens, args) == ["--extras=one"]


def test_explicit_options_replace_implicit_name(select_hook_args):
    args = [{"name": "extras", "options": ["--with"], "multiple": True}]
    assert select_hook_args(["-E", "ignored", "--with=dev"], args) == ["--with=dev"]
    assert select_hook_args(["-E", "ignored"], args) == []


def test_long_option_order_is_resolved_before_presence(select_hook_args):
    args = [{"name": "groups", "options": ["--with", "--extras"], "multiple": True}]
    assert select_hook_args(["-E", "ignored", "--with=dev"], args) == ["--with=dev"]
    assert select_hook_args(["-E", "ignored"], args) == []


def test_short_option_fallback_and_clustered_flags(select_hook_args):
    args = [
        {"name": "extras", "options": ["-E"], "multiple": True},
        {"name": "quiet", "type": "boolean"},
    ]
    assert select_hook_args(["-qEone", "--extras=two"], args) == [
        "-Eone",
        "-Etwo",
        "--quiet",
    ]


def test_only_supplied_declared_values_are_forwarded(select_hook_args):
    args = [
        {"name": "version", "positional": True},
        {"name": "output", "default": "hook-output"},
        {"name": "quiet", "type": "boolean"},
    ]
    assert select_hook_args([], args) == []
    assert select_hook_args(["-E", "ignored", "-o", "dist", "cleo-version"], args) == [
        "cleo-version",
        "--output=dist",
    ]
    assert select_hook_args(["-q"], None) == []


def test_combined_values_are_split_like_poetry_does(select_hook_args):
    args = [
        {"name": "groups", "options": ["--with"], "multiple": True},
        {"name": "extras", "multiple": True},
    ]
    tokens = ["--with=dev, test", "--with=docs", "--extras=one two", "-E", "three,four"]
    assert select_hook_args(tokens, args) == [
        "--with=dev",
        "--with=test",
        "--with=docs",
        "--extras=one",
        "--extras=two",
        "--extras=three,four",
    ]


def test_forwarded_values_survive_hook_parsing(
    select_hook_args, temp_pyproject, run_poe
):
    args = [{"name": "config-settings", "multiple": True}, {"name": "output"}]
    forwarded = select_hook_args(
        ["-c", "two words", "--config-settings=-leading", "-c", "", "--output="], args
    )
    project = temp_pyproject("""
        [tool.poe.poetry_hooks.post_install]
        ref = "report"
        args = [{name="config-settings", multiple=true}, {name="output"}]
        [tool.poe.tasks.report]
        expr = "[config_settings, output]"
    """)
    result = run_poe(*forwarded, cwd=project, poetry_hook="post_install")
    assert result.code == 0
    assert result.stdout == "[['two words', '-leading', ''], '']\n"


def test_list_requires_multiple_declaration(select_hook_args):
    from poethepoet.exceptions import PoePluginException

    with pytest.raises(PoePluginException, match="must declare multiple"):
        select_hook_args(["-E", "one"], [{"name": "extras"}])


@pytest.mark.parametrize("option", ["output", "extras"])
def test_boolean_rejects_option_value_without_revealing_it(select_hook_args, option):
    from poethepoet.exceptions import PoePluginException

    args = [{"name": option, "type": "boolean"}]
    with pytest.raises(
        PoePluginException, match="may not have type 'boolean'"
    ) as error:
        select_hook_args([f"--{option}=s3cret"], args)
    assert "s3cret" not in str(error.value)
    assert select_hook_args([], args) == []


def test_list_positional_forwards_every_value(select_hook_args):
    args = [
        {"name": "version", "positional": True},
        {"name": "packages", "positional": True, "multiple": True},
    ]
    assert select_hook_args(["1.2.3", "one", "two words"], args) == [
        "1.2.3",
        "one",
        "two words",
    ]
    assert select_hook_args(["1.2.3"], args) == ["1.2.3"]


def test_list_positional_requires_multiple_declaration(select_hook_args):
    from poethepoet.exceptions import PoePluginException

    args = [{"name": "packages", "positional": True}]
    with pytest.raises(PoePluginException, match="to receive 'packages'"):
        select_hook_args(["1.2.3", "one"], args)


def test_omitted_positionals_cannot_shift_later_values(select_hook_args):
    from poethepoet.exceptions import PoePluginException

    args = [
        {"name": "unmatched", "positional": True, "default": "default"},
        {"name": "version", "positional": True},
    ]
    with pytest.raises(PoePluginException, match="after omitted argument 'unmatched'"):
        select_hook_args(["1.2.3"], args)


def test_positional_values_cannot_become_flags(select_hook_args):
    from poethepoet.exceptions import PoePluginException

    args = [
        {"name": "version", "positional": True},
        {"name": "quiet", "type": "boolean"},
    ]
    with pytest.raises(PoePluginException, match="value starting with '-'"):
        select_hook_args(["--", "--quiet"], args)
