from __future__ import annotations

import os
import shlex
from collections.abc import (
    Callable,
    Iterable,
    Iterator,
    Mapping,
    Sequence,
)
from typing import TYPE_CHECKING, Any, TypeVar, overload

from ..helpers.parse import parse_template
from ..io import PoeIO

if TYPE_CHECKING:
    from pathlib import Path

    from ..config import PoeConfig
    from ..config.primitives import EnvDefault, EnvfileOption
    from ..helpers.parse.template import Template
    from .cache import EnvFileCache


_T = TypeVar("_T")
ArgPrimitive = str | bool | int | float
ArgVars = dict[str, ArgPrimitive | list[ArgPrimitive]]


class TaskEnv(Mapping[str, str]):
    _envfiles: EnvFileCache
    _env_vars: dict[str, str]
    _lazy_vars: dict[str, Callable[[], str]]
    _arg_vars: ArgVars
    _private_vars: set[str]

    def __init__(
        self,
        env: dict[str, str],
        args: ArgVars,
        envfiles: EnvFileCache,
        lazy_vars: dict[str, Callable[[], str]],
        private_vars: set[str],
    ):
        """
        TaskEnv instances should be created via the create class method or the
        clone instance method rather than direct instanciation
        """
        self._envfiles = envfiles
        self._env_vars = env
        self._lazy_vars = lazy_vars
        self._arg_vars = args
        self._private_vars = private_vars

    @classmethod
    def create(
        cls,
        config: PoeConfig,
        base_env: Mapping[str, str] | None = None,
        io: PoeIO | None = None,
        cwd: Path | str | None = None,
    ):
        """
        Create a base TaskEnv
        """

        from .cache import EnvFileCache

        base_env = dict(base_env or {})
        io = io or PoeIO.get_default_io()
        cwd = str(cwd or os.getcwd())
        # Share the config's GitRepo, so git is run (and missing git warned about) once
        git_repo = config.git_repo

        base_env["POE_ROOT"] = str(config.project_dir)

        # Inherit POE_PWD if set, e.g. when poe runs within a poe task. POE_CWD is an
        # undocumented alias kept for backwards compatibility.
        pwd = base_env.get("POE_PWD") or base_env.get("POE_CWD") or cwd
        base_env["POE_PWD"] = pwd
        base_env["POE_CWD"] = pwd

        if io:
            base_env["POE_VERBOSITY"] = str(io.verbosity)

        return TaskEnv(
            env=base_env,
            args={},
            envfiles=EnvFileCache(config.project_dir, io, git_repo),
            lazy_vars={
                "POE_GIT_DIR": lambda: str(git_repo.path or ""),
                "POE_GIT_ROOT": lambda: str(git_repo.main_path or ""),
            },
            private_vars=set(),
        )

    def clone(self, io: PoeIO | None = None):
        """
        Create a new TaskEnv based on this one as a base for a sub-task
        """

        env = dict(self._env_vars)
        if io:
            env["POE_VERBOSITY"] = str(io.verbosity)

        return TaskEnv(
            env=env,
            args=dict(self._arg_vars),
            envfiles=self._envfiles,
            lazy_vars=dict(self._lazy_vars),
            private_vars=set(self._private_vars),
        )

    def __getitem__(self, key: str) -> str:
        if (value := self.get(key)) is not None:
            return value
        raise KeyError(key)

    def __iter__(self) -> Iterator[str]:
        return iter(self._env_vars)

    def __len__(self):
        return len(self._env_vars)

    @overload
    def get(self, key: str, /) -> str | None: ...

    @overload
    def get(self, key: str, /, default: str) -> str: ...

    @overload
    def get(self, key: str, /, default: _T) -> str | _T: ...

    def get(self, key: str, /, default: Any = None) -> Any:
        """
        Get the string value for the requested variable
        """
        if key in self._env_vars:
            return self._env_vars[key]

        if key in self._lazy_vars:
            # Resolve and save requested lazy variable
            value = self._lazy_vars.pop(key)()
            self._env_vars[key] = value
            return value

        return default

    def to_dict(self) -> dict[str, str]:
        """
        Get all variables as string values
        """
        return dict(self._env_vars)

    def get_subprocess_env_vars(self) -> dict[str, str]:
        """
        Get all public variables as string values
        """
        return {
            key: value
            for key, value in self._env_vars.items()
            if key not in self._private_vars
        }

    def get_args(self) -> ArgVars:
        """
        Get own and inherited args
        """
        return dict(self._arg_vars)

    def fill_template(self, template: str | Template) -> str:
        """
        Resolve the given template with available variables.

        Accepts either a raw string (which will be parsed) or a pre-parsed
        Template AST node, avoiding a redundant parse when the caller already
        holds the tree.
        """
        if isinstance(template, str):
            template = parse_template(template)
        return template.resolve(self)

    def warn_unset_option_vars(
        self, template: str | Template, *, option: str, task_name: str, io: PoeIO
    ) -> Template:
        """
        Warn, once per run, about any variables that the template value of a task
        option references that are not set, and return the parsed template. Declared
        task args are exempt, since leaving an optional arg unset is deliberate.
        """
        if isinstance(template, str):
            from ..exceptions import PoeException
            from ..helpers.parse.core import ParseError

            try:
                template = parse_template(template)
            except ParseError as error:
                raise PoeException(
                    f"Couldn't parse the {option} option of task {task_name!r}", error
                ) from None
        for var_name in template.iter_unset_params(self):
            if var_name in self._arg_vars and var_name != "_extra_args":
                continue
            io.print_warning_once(
                ("unset-option-var", option, task_name, var_name),
                f"Variable ${var_name} referenced in the {option} option of task "
                f"{task_name!r} is not set",
            )
        return template

    def fill_option_template(
        self, template: str, *, option: str, task_name: str, io: PoeIO
    ) -> str:
        """
        Resolve the template value of a task option, warning about any variables it
        references that are not set.
        """
        return self.warn_unset_option_vars(
            template, option=option, task_name=task_name, io=io
        ).resolve(self)

    def set(self, key: str, value: str):
        """
        Set environment variables
        """
        if key.startswith("_") and not any(char.isupper() for char in key):
            self._private_vars.add(key)
        self._env_vars[key] = value

    def update(self, vals: dict[str, str]):
        """
        Set environment variables
        """
        for key, val in vals.items():
            if key.startswith("_") and not any(char.isupper() for char in key):
                self._private_vars.add(key)
            self._env_vars[key] = val

    def register_task_args(
        self,
        args: Mapping[str, Any],
        extra_args: Sequence[str],
        *,
        env_overrides: Mapping[str, str] | None = None,
    ):
        """
        Track typed argument variables, and map to env vars.

        env_overrides supplies explicit string representations without changing
        the typed argument values. Empty strings remain set in the environment.

        extra_args are stored as a private _extra_args list (accessible in script &
        expr tasks) and as POE_EXTRA_ARGS env var (accessible in all tasks as a
        shell-quoted, space-delimited string), but only if non-empty.
        """
        for key, value in args.items():
            self._arg_vars[key] = value

            if (
                env_overrides is not None
                and (string_value := env_overrides.get(key)) is not None
            ):
                self.set(key, string_value)
            elif value is None or value is False or value == []:
                # False or unset arg value maps to unset env var
                self._env_vars.pop(key, None)
            elif isinstance(value, list):
                self.set(key, " ".join(str(item) for item in value))
            else:
                self.set(key, str(value))

        if extra_args:
            self._arg_vars["_extra_args"] = list(extra_args)
            self._private_vars.add("_extra_args")
            self._env_vars["POE_EXTRA_ARGS"] = shlex.join(extra_args)

    def apply_env_config(
        self,
        envfile_option: str | EnvfileOption | Sequence[str | EnvfileOption],
        config_env: Mapping[str, str | EnvDefault],
        config_dir: Path,
        config_working_dir: Path,
    ):
        """
        Used for including env vars from global config, i.e. the envfile option then
        the env option of the project, an included file or a task package.
        If a value is provided as a mapping from `"default"` to `str` then it is only
        used if the associated key doesn't already have a value.
        """
        self.apply_envfiles(envfile_option, config_dir, config_working_dir)
        self.apply_env_vars(config_env, config_dir)

    def apply_envfiles(
        self,
        envfile_option: str | EnvfileOption | Sequence[str | EnvfileOption],
        config_dir: Path,
        config_working_dir: Path,
    ):
        """
        Load the env vars from the given envfile option, resolving envfile paths
        relative to config_working_dir.
        """
        if not envfile_option:
            return

        scoped_vars = self.clone()
        scoped_vars.set("POE_CONF_DIR", str(config_dir))

        for envfile_path, is_optional in _iter_envfile_paths(envfile_option):
            if git_var := _find_unset_git_var(envfile_path, scoped_vars):
                self._envfiles.skip_outside_git_repo(
                    envfile_path, git_var, optional=is_optional
                )
                continue
            resolved_envfile = config_working_dir.joinpath(
                parse_template(envfile_path, require_braces=True).resolve(scoped_vars)
            )
            self.update(
                self._envfiles.get(
                    resolved_envfile, optional=is_optional, base_env=self
                )
            )

    def apply_env_vars(
        self,
        config_env: Mapping[str, str | EnvDefault],
        config_dir: Path,
    ):
        """
        Set the env vars from the given env option, templating each value with the
        vars already set. A value given as a mapping from `"default"` to `str` is
        only used if the associated key doesn't already have a value.
        """
        scoped_vars = self.clone()
        scoped_vars.set("POE_CONF_DIR", str(config_dir))

        for key, value in (config_env or {}).items():
            if isinstance(value, str):
                value_str = value
            elif key not in scoped_vars:
                value_str = value["default"]
            else:
                continue

            # TODO: think about how to support lazy eval from args here
            resolved_value = parse_template(value_str, require_braces=True).resolve(
                scoped_vars
            )
            self.set(key, resolved_value)
            scoped_vars.set(key, resolved_value)


def _find_unset_git_var(path_template: str, env: TaskEnv) -> str | None:
    """
    Return the name of a git variable (POE_GIT_DIR or POE_GIT_ROOT) that the given
    path template references but that is empty, because the project is not inside a
    git repo. Otherwise such a path would resolve relative to the filesystem root.
    """
    for var_name in ("POE_GIT_DIR", "POE_GIT_ROOT"):
        if f"${{{var_name}}}" in path_template and not env.get(var_name):
            return var_name
    return None


def _iter_envfile_paths(
    envfile_option: str | EnvfileOption | Sequence[str | EnvfileOption],
    is_optional: bool = False,
) -> Iterable[tuple[str, bool]]:
    """
    Yield (envfile_path, is_optional) tuples from whatever form of envfile_option is
    provided.
    """

    if isinstance(envfile_option, str):
        yield envfile_option, is_optional
    elif isinstance(envfile_option, list | tuple):
        for item in envfile_option:
            # Items may be paths or tables of expected/optional paths
            yield from _iter_envfile_paths(item, is_optional)
    elif isinstance(envfile_option, dict):
        if (expected := envfile_option.get("expected")) is not None:
            yield from _iter_envfile_paths(expected, False)
        if (optional := envfile_option.get("optional")) is not None:
            yield from _iter_envfile_paths(optional, True)
