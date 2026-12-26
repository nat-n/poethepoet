from __future__ import annotations

import os
import sys
from typing import IO, TYPE_CHECKING, Any

from .styles import Style

if TYPE_CHECKING:
    from collections.abc import Hashable

POE_DEBUG = os.environ.get("POE_DEBUG", "0") == "1"


def guess_ansi_support(file) -> bool:
    if (no_color := os.environ.get("NO_COLOR")) and no_color[0] != "0":
        # https://no-color.org/
        return False

    if (force_color := os.environ.get("FORCE_COLOR")) and force_color[0] != "0":
        # https://force-color.org/
        return True

    if (
        os.environ.get("GITHUB_ACTIONS", "false") == "true"
        and "PYTEST_CURRENT_TEST" not in os.environ
    ):
        return True

    return (
        (sys.platform != "win32" or "ANSICON" in os.environ)
        and hasattr(file, "isatty")
        and file.isatty()
    )


class PoeIO:
    """
    Manages input and output streams, verbosity levels, and message styling.
    """

    output: IO
    error_output: IO
    input: IO
    style: Style
    _baseline_verbosity: int
    _verbosity_offset: int | None
    _issued_warnings: set[Hashable]

    _default_io: PoeIO | None = None

    def __init__(
        self,
        *,
        parent: PoeIO | None = None,
        output: IO | None = None,
        error: IO | None = None,
        input: IO | None = None,
        baseline_verbosity: int | None = None,
        verbosity_offset: int | None = None,
        ansi: bool | None = None,
        make_default: bool = True,
        new_warning_scope: bool = False,
    ):
        """
        A child IO shares its parent's record of warnings printed with
        print_warning_once, unless new_warning_scope is set.
        """
        self.output = output or (parent.output if parent else sys.stdout)
        self.error_output = error or (parent.error_output if parent else sys.stderr)
        self.input = input or (parent.input if parent else sys.stdin)
        self._issued_warnings = (
            parent._issued_warnings if parent and not new_warning_scope else set()
        )
        self.style = Style(
            ansi
            if ansi is not None
            else (parent.ansi_enabled if parent else guess_ansi_support(output))
        )

        if POE_DEBUG:
            self._baseline_verbosity = 3
            self._verbosity_offset = 0
        else:
            self._baseline_verbosity = (
                baseline_verbosity
                if baseline_verbosity is not None
                else parent._baseline_verbosity
                if parent
                else 0
            )
            self._verbosity_offset = (
                verbosity_offset
                if verbosity_offset is not None
                else parent._verbosity_offset
                if parent
                else None
            )

        # First instance of PoeIO becomes the default IO
        if make_default:
            self.__class__._default_io = self

    @classmethod
    def get_default_io(cls) -> PoeIO:
        if cls._default_io is None:
            cls._default_io = cls()
        return cls._default_io

    @property
    def ansi_enabled(self) -> bool:
        """
        Returns whether ANSI based styling is currently enabled for this IO's
        output. The style palette is the authority for this setting.
        """
        return self.style.ansi_enabled

    @property
    def verbosity(self) -> int:
        """
        Returns the current verbosity level, which is the base verbosity plus any
        verbosity offset from the command line arguments.
        """
        return self._baseline_verbosity + (self._verbosity_offset or 0)

    @property
    def verbosity_offset_was_set(self) -> bool:
        """
        Returns whether the verbosity offset was set explicitly, such as by the -v or -q
        CLI flags.
        """
        return self._verbosity_offset is not None

    def configure(
        self,
        *,
        ansi_enabled: bool | None = None,
        baseline: int | None = None,
        offset: int | None = None,
        dont_override: bool = False,
    ):
        may_override = not dont_override
        if ansi_enabled is not None and may_override:
            self.style.ansi_enabled = ansi_enabled
        if POE_DEBUG:
            # POE_DEBUG pins the verbosity to the debug level set in __init__
            return
        if baseline is not None and (self._baseline_verbosity is None or may_override):
            self._baseline_verbosity = baseline
        if offset is not None and (self._verbosity_offset is None or may_override):
            self._verbosity_offset = offset

    def print(
        self,
        message: str,
        *values: Any,
        message_verbosity: int = 0,
        end: str = "\n",
    ):
        if self._check_verbosity(message_verbosity):
            if values:
                message = message % values
            self.write_out(message, end=end)

    def print_warning(
        self,
        message: str,
        *values: Any,
        message_verbosity: int = -1,
        prefix: str | None = None,
        end: str = "\n",
    ):
        if self._check_verbosity(message_verbosity):
            if prefix is None:
                prefix = f"{self.style.warning('Warning:')} "
            if values:
                message = message % values
            self.write_err(prefix + message)

    def print_warning_once(
        self,
        key: Hashable,
        message: str,
        *values: Any,
        message_verbosity: int = -1,
    ):
        """
        Print a warning unless one with the same key was already printed in this
        warning scope, which covers a task run including its subtasks.
        """
        if key in self._issued_warnings or not self._check_verbosity(message_verbosity):
            return
        self._issued_warnings.add(key)
        self.print_warning(message, *values, message_verbosity=message_verbosity)

    def print_error(
        self,
        message: str,
        *values: Any,
        message_verbosity: int = -2,
        end: str = "\n",
    ):
        if self._check_verbosity(message_verbosity):
            if values:
                message = message % values
            self.write_err(message, end=end)

    def print_poe_action(
        self,
        arrow: str,
        action: str,
        message_verbosity: int = 0,
    ):
        if self._check_verbosity(message_verbosity):
            self.write_err(
                f"{self.style.poe_prefix(f'Poe {arrow}')} {self.style.action(action)}"
            )

    def print_debug(
        self,
        message: str,
        *values: Any,
        message_verbosity: int = 3,
        end: str = "\n",
    ):
        if self._check_verbosity(message_verbosity):
            if values:
                message = message % values
            self.write_err(message, end=end)

    def is_debug_enabled(self) -> bool:
        """
        Check if the debug verbosity level is enabled.
        """
        return self._check_verbosity(3)

    def _check_verbosity(self, message_verbosity: int) -> bool:
        """
        Check if the message should be printed based on the current verbosity level.
        """
        return message_verbosity <= (
            self._baseline_verbosity + (self._verbosity_offset or 0)
        )

    def write_out(self, message: str, *, end: str = "\n"):
        safe_print(message, end=end, file=self.output)

    def write_err(self, message: str, *, end: str = "\n"):
        safe_print(message, end=end, file=self.error_output)


def safe_print(message: str = "", *, end: str = "\n", file: IO | None = None):
    """
    Print the message, replacing any characters that the stream can't encode with
    backslash escapes instead of raising a UnicodeEncodeError. This can happen with an
    emoji in a task's help when output is redirected on Windows (e.g. cp1252).

    Writes to the current sys.stdout by default.
    """
    if file is None:
        file = sys.stdout
    try:
        print(message, end=end, file=file, flush=True)
    except UnicodeEncodeError:
        encoding = getattr(file, "encoding", None) or "utf-8"
        message = message.encode(encoding, "backslashreplace").decode(encoding)
        print(message, end=end, file=file, flush=True)
