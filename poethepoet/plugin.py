from __future__ import annotations

from typing import TYPE_CHECKING, cast

from cleo.commands.command import Command
from cleo.events.console_events import COMMAND, TERMINATE
from cleo.events.console_terminate_event import ConsoleTerminateEvent
from poetry.console.application import COMMANDS, Application
from poetry.plugins.application_plugin import ApplicationPlugin

from .exceptions import PoeException, PoePluginException

if TYPE_CHECKING:
    from collections.abc import Mapping
    from typing import Any

    from cleo.events.console_command_event import ConsoleCommandEvent
    from cleo.events.event_dispatcher import EventDispatcher
    from cleo.io.io import IO
    from cleo.io.outputs.stream_output import StreamOutput

    from .config import PoeConfig
    from .task.args import ArgsDef


# List options with values that poetry further splits by the given separator, where None
# means any whitespace, e.g. `--with=test,docs` or `--extras="mysql pgsql"`
_SPLIT_OPTIONS = {"with": ",", "without": ",", "only": ",", "extras": None}


class PoeCommand(Command):
    prefix: str
    command_prefix: str = "poe"
    poe_config: PoeConfig

    def __init__(self):
        super().__init__()
        # bypass cleo's option parsing
        self._ignore_validation_errors = True

    def _get_argv(self):
        """
        Get args to pass to poe

        Discard any tokens prefixed with "-" preceding the task name.
        """
        tokenized_input = self.io.input._tokens[:]
        task_name_index = _index_of_first_non_option(tokenized_input)
        tokenized_input = tokenized_input[task_name_index:]
        task_name = tokenized_input[0][len(self.prefix) :].strip()
        task_args = tokenized_input[1:]
        return (task_name, *task_args) if task_name else task_args

    def handle(self):
        poe = self.get_poe(self.application, self.io)
        task_status = poe(cli_args=self._get_argv())

        if task_status:
            raise SystemExit(task_status)

    @classmethod
    def get_poe(
        cls, application: Application, io: IO, poe_config: PoeConfig | None = None
    ):
        from .app import PoeThePoet

        try:
            import shutil

            from poetry.utils.env import EnvManager

            poetry_env = EnvManager(application.poetry).get()
            poetry_env_path = poetry_env.path
            if (
                not poetry_env.is_venv()
                and application.poetry.config.get("virtualenvs.create")
                and shutil.which("poetry")
            ):
                # There's no virtualenv yet, so this is just the python that poetry
                # would create one from. Leave it to the executor to use poetry run.
                poetry_env_path = None
        except:  # noqa: E722
            poetry_env_path = None

        poe_config = poe_config or cls.poe_config

        poe = PoeThePoet(
            config=poe_config,
            output=cast("StreamOutput", io.output).stream,
            poetry_env_path=str(poetry_env_path) if poetry_env_path else None,
            program_name=f"poetry {cls.command_prefix}",
            # Suppress global CLI options on poe that don't work as a poetry plugin
            suppress_args=(
                "help",
                "version",
                "verbosity",
                "project_root",
                "legacy_project_root",
                "ansi",
            ),
        )

        if io.output.is_quiet():
            poe.modify_verbosity(-1)
        elif io.is_verbose():
            poe.modify_verbosity(1)
        elif io.is_very_verbose():
            poe.modify_verbosity(2)

        return poe


class PoetryPlugin(ApplicationPlugin):
    def activate(self, application: Application) -> None:
        try:
            return self._activate(application)

        except:  # noqa: E722
            import os
            import sys

            debug = bool(int(os.environ.get("DEBUG_POE_PLUGIN", "0")))
            print(
                "error: poethepoet plugin encountered an error."
                + ("" if debug else " Set DEBUG_POE_PLUGIN=1 for details."),
                file=sys.stderr,
            )
            if debug:
                import traceback

                traceback.print_exc()
                raise SystemExit(1)

    def _activate(self, application: Application) -> None:
        try:
            poe_config = self._get_config(application)
        except RuntimeError:
            # If there's no pyproject.toml then probably that's OK, don't freak out
            return

        command_prefix = poe_config._project_config.get("poetry_command").strip()
        PoeCommand.command_prefix = command_prefix

        poe_tasks = poe_config.get_tasks()
        self._validate_command_prefix(command_prefix)

        if command_prefix in COMMANDS:
            raise PoePluginException(
                f"The configured command prefix {command_prefix!r} conflicts with a "
                "poetry command. Please configure a different command prefix."
            )

        if command_prefix == "":
            for task_name, task in poe_tasks.items():
                if task_name in COMMANDS:
                    raise PoePluginException(
                        f"Poe task {task_name!r} conflicts with a poetry command. "
                        "Please rename the task or the configure a command prefix."
                    )
                if task_name.startswith("_"):
                    continue
                self._register_command(
                    application, poe_config, task_name, task.help_text
                )
        else:
            self._register_command(
                application,
                poe_config,
                "",
                "Run poe tasks defined for this project",
                command_prefix,
            )
            for task_name, task in poe_tasks.items():
                if task_name.startswith("_"):
                    continue
                self._register_command(
                    application,
                    poe_config,
                    task_name,
                    task.help_text,
                    f"{command_prefix} ",
                )

        self._monkey_patch_cleo(command_prefix, list(poe_tasks.keys()))

        self._register_command_event_handler(
            application, poe_config._project_config.get("poetry_hooks", {}), poe_config
        )

    @classmethod
    def _get_config(cls, application: Application) -> PoeConfig:
        from .config import PoeConfig

        # Try respect poetry's '--directory' if set
        try:
            pyproject_dir = application.poetry.pyproject_path.parent
        except AttributeError:
            pyproject_dir = None

        poe_config = PoeConfig(cwd=pyproject_dir)
        poe_config.load_sync(strict=False)

        # Auto could still miss that this is a poetry project, or that poetry is
        # available, for example if poetry isn't on the PATH
        poe_options = cast("dict[str, Any]", poe_config._project_config.poe_options)
        if poe_options.get("executor", "auto") in ("auto", {"type": "auto"}):
            poe_options["executor"] = "poetry"

        return poe_config

    def _validate_command_prefix(self, command_prefix: str):
        if command_prefix and not command_prefix.isalnum():
            raise PoePluginException(
                "Provided value in pyproject.toml for tool.poe.poetry_command "
                f"{command_prefix!r} is invalid. Only alphanumeric values are allowed."
            )

    def _register_command(
        self,
        application: Application,
        poe_config: PoeConfig,
        task_name: str,
        task_help: str,
        prefix: str = "",
    ):
        command_name = prefix + task_name
        application.command_loader.register_factory(
            command_name,
            type(
                (task_name or prefix).replace("-", "").capitalize() + "Command",
                (PoeCommand,),
                {
                    "name": command_name,
                    "description": task_help,
                    "prefix": prefix,
                    "poe_config": poe_config,
                },
            ),
        )

    def _register_command_event_handler(
        self, application: Application, hooks: Mapping[str, Any], poe_config: PoeConfig
    ):
        if not hooks:
            return
        dispatcher = application.event_dispatcher
        if dispatcher is None:
            raise PoePluginException("Poetry's event dispatcher is unavailable")

        pre_hooks = {}
        post_hooks = {}
        for key in hooks:
            prefix, separator, command = key.partition("_")
            if prefix not in ("pre", "post") or not separator or not command:
                continue
            command = command.replace("_", " ")
            if prefix == "pre":
                pre_hooks[command] = key
            if prefix == "post":
                post_hooks[command] = key

        if pre_hooks:
            dispatcher.add_listener(
                COMMAND,
                self._get_command_event_handler(pre_hooks, application, poe_config),
            )
        if post_hooks:
            dispatcher.add_listener(
                TERMINATE,
                self._get_command_event_handler(post_hooks, application, poe_config),
            )

    def _get_command_event_handler(
        self, hooks: dict[str, str], application: Application, poe_config: PoeConfig
    ):
        def command_event_handler(
            event: ConsoleCommandEvent | ConsoleTerminateEvent,
            event_name: str,
            dispatcher: EventDispatcher,
        ) -> None:
            hook = hooks.get(event.command.name or "")
            if not hook:
                return

            if not event.command._ignore_validation_errors:
                # Cleo ignores any error from parsing the command line until after
                # COMMAND hooks are run, and stops reading arguments at the first one.
                # Parse again to raise the error instead of running the hook.
                event.io.input.bind(event.command.definition)

            definition = poe_config._project_config.options.poetry_hooks[hook]
            if isinstance(definition, str) and not definition.strip():
                # Use stderr to keep the output of the poetry command usable in scripts
                event.io.write_error_line(
                    f"<warning>Warning: Skipping empty poetry hook {hook!r}</warning>"
                )
                return

            poe = PoeCommand.get_poe(application, event.io, poe_config)
            try:
                args = _get_hook_args(
                    event.io,
                    definition.get("args") if isinstance(definition, dict) else None,
                )
                task_status = poe.run_poetry_hook(hook, args=args)
            except PoeException as error:
                poe.io.print_error(f"Error in Poetry hook {hook!r}: {error.msg}")
                task_status = 1

            if task_status:
                if isinstance(event, ConsoleTerminateEvent) and event.exit_code:
                    # Exiting here would stop poetry from reporting its own error
                    event.io.write_line(
                        "<error>Hook task failed after the command had already "
                        "failed</error>"
                    )
                    return
                event.io.write_line(
                    "<error>Cancelling command due to failed hook task</error>"
                )
                raise SystemExit(task_status)

        return command_event_handler

    def _monkey_patch_cleo(self, prefix: str, task_names: list[str]):
        """
        Cleo is quite opinionated about CLI structure and loose about how options are
        used, and so doesn't currently support individual commands having their own way
        of interpreting arguments, and forces them to inherit certain options from the
        application. This is a problem for poe which requires that global options are
        provided before the task name, and everything after the task name is interpreted
        ONLY in terms of the task.

        This hack monkey-patches internals of Cleo that are invoked directly after
        plugin's are loaded by poetry, and exploits a feature whereby argument and
        option parsing are effectively disabled following any occurrence of a "--" on
        the command line, but parsing of the command name still works! Thus the solution
        is to detect when it is a command from this plugin that is about to be executed
        and insert the "--" token at the start of the tokens list of the ArgvInput
        instance that the application is about to read the CLI options from.

        Hopefully this doesn't get broken by a future update to poetry or cleo :S
        """

        import cleo.application

        continue_run = cleo.application.Application._run

        def _run(self, io):
            # Trick cleo to ignoring arguments and options following one of the commands
            # from this plugin by injecting a '--' token at the start of the list of
            # command line tokens
            tokens = io.input._tokens
            task_name_index = _index_of_first_non_option(tokens)
            poe_commands = (prefix,) if prefix else task_names
            if (
                0 <= task_name_index < len(tokens)
                and tokens[task_name_index] in poe_commands
            ):
                # update tokens list in place
                tokens.insert(task_name_index, "--")

            return continue_run(self, io)

        # Apply the patch
        cleo.application.Application._run = _run  # type: ignore[method-assign]


def _get_hook_args(io: IO, args: ArgsDef | None) -> list[str]:
    """
    Select explicitly supplied Cleo inputs and re-emit them using the hook's options.

    Cleo's public input properties merge defaults. The private dictionaries retain
    only supplied values, with short options already resolved to canonical names.
    Resolve matches before looking at values so spelling and omission cannot change
    the destination. Long options beat shortcuts; ties follow declaration order.
    """
    if not args:
        return []

    from .task.args import ArgSpec

    specs = list(ArgSpec.parse(args))
    definition = io.input._definition
    candidates: list[tuple[int, int, int, str, str]] = []
    for arg_index, arg in enumerate(specs):
        if arg.positional:
            continue
        for option_index, option in enumerate(arg.options):
            if option.startswith("--") and definition.has_option(option[2:]):
                candidates.append((0, arg_index, option_index, option[2:], option))
            elif option.startswith("-") and definition.has_shortcut(option[1:]):
                candidates.append(
                    (
                        1,
                        arg_index,
                        option_index,
                        definition.shortcut_to_name(option[1:]),
                        option,
                    )
                )

    selected: dict[int, tuple[str, str]] = {}
    claimed: set[str] = set()
    for _, arg_index, _, name, option in sorted(candidates):
        if name not in claimed and arg_index not in selected:
            selected[arg_index] = (name, option)
            claimed.add(name)

    positionals: list[str] = []
    options: list[str] = []
    omitted_positional: str | None = None
    for arg_index, arg in enumerate(specs):
        if arg.positional:
            if (value := io.input._arguments.get(arg.options[0])) is None:
                omitted_positional = arg.name
                continue
            if omitted_positional is not None:
                raise PoePluginException(
                    f"Cannot forward positional argument {arg.name!r} after omitted "
                    f"argument {omitted_positional!r}; reorder the hook's positional "
                    "arguments so omitted arguments come last"
                )
            if isinstance(value, list) and not arg.multiple:
                raise PoePluginException(
                    f"Hook argument {arg.name!r} must declare multiple "
                    f"to receive {arg.options[0]!r}"
                )
            values = [
                str(item) for item in (value if isinstance(value, list) else [value])
            ]
            if any(item.startswith("-") for item in values):
                raise PoePluginException(
                    f"Cannot forward a value starting with '-' to positional "
                    f"hook argument {arg.name!r}"
                )
            positionals.extend(values)
            continue
        if arg_index not in selected:
            continue
        name, option = selected[arg_index]
        if name not in io.input._options:
            continue
        value = io.input._options[name]
        if definition.option(name).is_flag():
            options.append(option)
        elif value is not None:
            if arg.type == "boolean":
                # Checked here because argparse would include the value in its error
                raise PoePluginException(
                    f"Hook argument {arg.name!r} may not have type 'boolean' "
                    f"to receive the value of --{name}"
                )
            if isinstance(value, list) and not arg.multiple:
                raise PoePluginException(
                    f"Hook argument {arg.name!r} must declare multiple "
                    f"to receive --{name}"
                )
            values = value if isinstance(value, list) else [value]
            if isinstance(value, list) and name in _SPLIT_OPTIONS:
                values = [
                    part.strip()
                    for item in value
                    for part in item.split(_SPLIT_OPTIONS[name])
                ]
            if not values:
                options.append(option)
            options.extend(
                f"{option}={item}" if option.startswith("--") else f"{option}{item}"
                for item in values
            )

    return [*positionals, *options]


def _index_of_first_non_option(tokens: list[str]):
    """
    Find the index of the first token that doesn't start with `-`, and isn't directly
    preceded by either `--project` or `--directory`.

    Returns len(tokens) if none is found.
    """

    options_with_args = ("--project", "--directory")
    previous_token = ""
    for index, token in enumerate(tokens):
        if token[0] != "-" and previous_token not in options_with_args:
            return index
        previous_token = token

    return len(tokens)
