from collections.abc import Mapping, Sequence
from types import MappingProxyType
from typing import Any, NoReturn, TypedDict

from ..options.annotations import option_annotation

EmptyDict: Mapping = MappingProxyType({})


class ExecutorConfig(dict):
    """
    An executor option's config, which can't be changed once created, and remembers
    where it was configured so that messages about it can say so. It's a dict so
    that option validation accepts it. Copies made with dict() or {**config} are
    plain dicts without the source.
    """

    __slots__ = ("source",)

    source: str | None

    def __init__(
        self, config: Mapping[str, Any] = EmptyDict, /, *, source: str | None = None
    ):
        super().__init__(config)
        self.source = source

    @classmethod
    def wrap(cls, value: Any, source: str) -> Any:
        """
        Make an ExecutorConfig from an executor option given as a type name or a
        table, and leave any other value for option validation to report.
        """
        if isinstance(value, str):
            return cls({"type": value}, source=source)
        if isinstance(value, Mapping):
            return cls(value, source=source)
        return value

    def _immutable(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise TypeError("Executor config can't be changed once created")

    __setitem__ = __delitem__ = __ior__ = _immutable  # type: ignore[assignment]
    clear = pop = popitem = setdefault = update = _immutable  # type: ignore[assignment]

    def copy(self) -> "ExecutorConfig":
        return ExecutorConfig(self, source=self.source)

    def __or__(self, other: Any) -> "ExecutorConfig":
        if not isinstance(other, Mapping):
            return NotImplemented
        return ExecutorConfig({**self, **other}, source=self.source)

    def __reduce__(self):
        # Rebuilt from its items in one step, since it can't be filled item by item
        return (_restore_executor_config, (dict(self), self.source))


def _restore_executor_config(
    config: Mapping[str, Any], source: str | None
) -> ExecutorConfig:
    """
    Rebuild an ExecutorConfig when it's copied or unpickled.
    """
    return ExecutorConfig(config, source=source)


@option_annotation
class EnvDefault(TypedDict):
    default: str
    """
    A default value for an environment variable that will be used only if the
    variable is not already set.
    """


@option_annotation
class EnvfileOption(TypedDict, total=False):
    expected: str | Sequence[str]
    """
    Provide one or more env files to be loaded before running this task. Emit a
    warning if any specified envfile is missing.
    """

    optional: str | Sequence[str]
    """
    Provide one or more env files to be loaded before running this task. Do not
    emit a warning even if a specified envfile is missing.
    """


EnvfileOption.__optional_keys__ = frozenset({"expected", "optional"})
