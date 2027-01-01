import asyncio
import json
import os
import re
import shlex
import shutil
import signal
import sys
import time
import tomllib
import venv
from collections.abc import Mapping
from contextlib import contextmanager, suppress
from io import StringIO
from pathlib import Path
from subprocess import PIPE, Popen, TimeoutExpired
from typing import Any, NamedTuple, cast

import pytest
import virtualenv

from poethepoet.app import PoeThePoet
from poethepoet.executor.base import PoeProcess
from poethepoet.virtualenv import Virtualenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PROJECT_TOML = PROJECT_ROOT / "pyproject.toml"

# Tests write scratch files under tests/temp (including a uv cache, which can
# contain third-party packages' own tests), so don't collect from there.
collect_ignore = ["temp"]


@pytest.fixture(scope="session")
def is_windows():
    return sys.platform == "win32"


@pytest.fixture
def delay_factor(request):
    execution_count = getattr(request.node, "execution_count", 1)
    return 2 ** (execution_count - 1)


@pytest.fixture(scope="session")
def pyproject():
    with PROJECT_TOML.open("rb") as toml_file:
        return tomllib.load(toml_file)


@pytest.fixture(scope="session")
def poe_project_path():
    return PROJECT_ROOT


@pytest.fixture(scope="session")
def tests_temp_dir():
    result = PROJECT_ROOT / "tests" / "temp"
    result.mkdir(parents=True, exist_ok=True)
    return result


@pytest.fixture(scope="session")
def projects():
    """
    General purpose provider of paths to test projects with the conventional layout
    """
    base_path = PROJECT_ROOT / "tests" / "fixtures"
    projects = {
        re.match(r"^([_\w]+)_project", path.name).groups()[0]: path.resolve()
        for path in base_path.glob("*_project")
    }

    projects.update(
        {
            f"{project_key}/"
            + re.match(
                rf".*?/{project_key}_project/([_\w\/]+?)(:?\/pyproject)?.toml$",
                path.as_posix(),
            ).groups()[0]: path
            for project_key, project_path in projects.items()
            for path in project_path.glob("**/*.toml")
            if "site-packages" not in str(path)
        }
    )
    return projects


@pytest.fixture(scope="session")
def low_verbosity_project_path():
    return PROJECT_ROOT.joinpath("tests", "fixtures", "low_verbosity")


@pytest.fixture(scope="session")
def high_verbosity_project_path():
    return PROJECT_ROOT.joinpath("tests", "fixtures", "high_verbosity")


@pytest.fixture
def temp_file(tmp_path):
    # not using NamedTemporaryFile here because it doesn't work on windows
    tmpfilepath = tmp_path / "tmp_test_file"
    tmpfilepath.touch()
    return tmpfilepath


class PoeTestRunResult(NamedTuple):
    invocation: tuple[str, ...]
    code: int
    path: Path
    capture: str
    stdout: str
    stderr: str

    def __str__(self):
        return (
            "PoeTestRunResult(\n"
            f"  invocation={self.invocation},\n"
            f"  code={self.code!r},\n"
            f"  path={self.path},\n"
            f"  capture=`{self.capture}`,\n"
            f"  stdout=`{self.stdout}`,\n"
            f"  stderr=`{self.stderr}`,\n"
            ")"
        )

    def assert_no_err(self):
        # Only stderr output allowed is from poetry creating its venv
        assert all(
            line.startswith("Creating virtualenv ") for line in self.stderr.splitlines()
        )

    @property
    def capture_lines(self):
        return self.capture.strip().splitlines()

    @property
    def output_lines(self):
        return self.stdout.strip().splitlines()


def build_poe_test_env(env: Mapping[str, str] | None = None) -> dict[str, str]:
    """
    Build a base environment for test runs that matches the subprocess fixture's
    semantics more closely than a direct pass-through of os.environ.
    """

    base_env = dict(os.environ)
    for var_name in (
        "VIRTUAL_ENV",
        "POE_CWD",
        "POE_PWD",
        "POE_PROJECT_DIR",
        "POE_DEBUG",
    ):
        base_env.pop(var_name, None)

    xdg_cache = PROJECT_ROOT / "tests" / "temp" / "xdg_cache"
    uv_cache = PROJECT_ROOT / "tests" / "temp" / "uv_cache"
    xdg_cache.mkdir(parents=True, exist_ok=True)
    uv_cache.mkdir(parents=True, exist_ok=True)
    base_env.setdefault("XDG_CACHE_HOME", str(xdg_cache))
    base_env.setdefault("UV_CACHE_DIR", str(uv_cache))

    if env:
        base_env.update(env)

    return base_env


@contextmanager
def patched_environ(env: Mapping[str, str]):
    """
    Temporarily replace os.environ so parser- and IO-level startup reads see the same
    environment mapping that the fixture passes into PoeThePoet.
    """

    previous_env = dict(os.environ)
    os.environ.clear()
    os.environ.update(env)
    try:
        yield
    finally:
        os.environ.clear()
        os.environ.update(previous_env)


class PoeTestRunHandle(NamedTuple):
    invocation: tuple[str, ...]
    working_dir: str
    process: Popen
    capture_path: Path

    def result(self, timeout: int = 60) -> PoeTestRunResult:
        returncode = 0
        try:
            task_out, task_err = self.process.communicate(timeout=timeout)
        except TimeoutExpired as error:
            returncode = 124
            self.process.send_signal(signal.SIGINT)
            task_out = error.stdout or b""
            task_err = error.stderr or b""

        with self.capture_path.open("rb") as output_file:
            captured_output = (
                output_file.read().decode(errors="ignore").replace("\r\n", "\n")
            )

        result = PoeTestRunResult(
            invocation=self.invocation,
            code=returncode or self.process.returncode,
            path=Path(self.working_dir),
            capture=captured_output,
            stdout=task_out.decode(errors="ignore").replace("\r\n", "\n"),
            stderr=task_err.decode(errors="ignore").replace("\r\n", "\n"),
        )
        print(result)  # when a test fails this is usually useful to debug
        return result


@pytest.fixture
def run_poe_subproc_handle(temp_file, is_windows):
    coverage_setup = (
        "from coverage import Coverage;"
        rf"Coverage(data_file=r\"{PROJECT_ROOT.joinpath('.coverage')}\").start();"
    )
    wrapper_script_template = (
        '"{coverage_setup}'
        "import json;"
        "from poethepoet.app import PoeThePoet;"
        "from pathlib import Path;"
        r"poe = PoeThePoet(cwd=r\"{cwd}\", config={config}, output={output});"
        'exit(poe([{run_args}]));"'
    )

    def run_poe_subproc_handle(
        *run_args: str,
        cwd: str,
        config_arg: str = "None",
        shell: bool = False,
        coverage: bool = not is_windows,
        env: dict[str, str] | None = None,
    ) -> PoeTestRunHandle:
        wrapper_script = wrapper_script_template.format(
            coverage_setup=(coverage_setup if coverage else ""),
            cwd=cwd,
            config=config_arg,
            run_args=",".join(f'r\\"{arg}\\"' for arg in run_args),
            output=rf"open(r\"{temp_file}\", \"w\")",
        )

        subproc_env = build_poe_test_env(env)

        if coverage:
            subproc_env["COVERAGE_PROCESS_START"] = str(PROJECT_TOML)

        poeproc = Popen(
            (
                f"{sys.executable} -c {wrapper_script}"
                if shell
                else [sys.executable, "-c", *shlex.split(wrapper_script)]
            ),
            shell=shell,
            stdout=PIPE,
            stderr=PIPE,
            env=subproc_env,
        )
        return PoeTestRunHandle(
            invocation=run_args,
            working_dir=cwd,
            process=poeproc,
            capture_path=temp_file,
        )

    return run_poe_subproc_handle


@pytest.fixture
def run_poe_subproc(run_poe_subproc_handle, projects, tmp_path, is_windows):
    def run_poe_subproc(
        *run_args: str,
        cwd: str | None = None,
        config: Mapping[str, Any] | None = None,
        shell: bool = False,
        coverage: bool = not is_windows,
        env: dict[str, str] | None = None,
        project: str | None = None,
        timeout: int = 30,
    ) -> PoeTestRunResult:
        if cwd is None:
            cwd = str(projects.get(project, projects["example"]))

        if config is not None:
            config_path = tmp_path.joinpath("tmp_test_config_file")
            with config_path.open("w") as config_file:
                json.dump(config, config_file)
            config_arg = rf"json.load(open(r\"{config_path}\"))"

        else:
            config_arg = "None"

        handle = run_poe_subproc_handle(
            *run_args,
            cwd=cwd,
            config_arg=config_arg,
            shell=shell,
            coverage=coverage,
            env=env,
        )
        result = handle.result(timeout=timeout)
        print(result)  # when a test fails this is usually useful to debug
        return result

    return run_poe_subproc


@pytest.fixture
def run_poe(capfd, projects):
    def run_poe(
        *run_args: str,
        cwd: Path | str = projects["example"],
        config: Mapping[str, Any] | None = None,
        project: str | None = None,
        config_name=None,
        program_name="poe",
        env: Mapping[str, str] | None = None,
        poetry_hook: str | None = None,
    ) -> PoeTestRunResult:
        cwd = projects.get(project, cwd)
        output_capture = StringIO()
        run_env = build_poe_test_env(env)
        with patched_environ(run_env):
            poe = PoeThePoet(
                cwd=cwd,
                config=config,
                output=output_capture,
                config_name=config_name,
                program_name=program_name,
                env=run_env,
            )
            result_code = (
                poe.run_poetry_hook(poetry_hook, args=run_args)
                if poetry_hook is not None
                else poe(run_args)
            )
        output_capture.seek(0)
        captured_out, captured_err = capfd.readouterr()
        return PoeTestRunResult(
            run_args,
            result_code,
            Path(cwd),
            output_capture.read().replace("\r\n", "\n"),
            captured_out.replace("\r\n", "\n"),
            captured_err.replace("\r\n", "\n"),
        )

    return run_poe


@pytest.fixture
def run_poe_main(capsys, projects):
    def run_poe_main(
        *cli_args: str,
        cwd: Path | str = projects["example"],
        project: str | None = None,
    ) -> PoeTestRunResult:
        cwd = projects.get(project, cwd)
        from poethepoet import main

        prev_cwd = os.getcwd()
        os.chdir(cwd)
        sys.argv = ("poe", *cli_args)
        try:
            main()
            result = PoeTestRunResult(cli_args, 0, Path(cwd), "", *capsys.readouterr())
        except SystemExit as error:
            result = PoeTestRunResult(
                cli_args, error.args[0], Path(cwd), "", *capsys.readouterr()
            )
        finally:
            os.chdir(prev_cwd)
        print(result)
        return result

    return run_poe_main


def run_poetry(use_venv, poe_project_path, version):
    venv_location = poe_project_path / "tests" / "temp" / f"poetry_venv_{version}"

    def run_poetry(
        args: list[str],
        cwd: Path | str,
        env: dict[str, str | None] | None = None,
    ):
        """
        Run poetry with the given env vars, where None means the variable is unset
        """
        venv = Virtualenv(venv_location)
        env_vars = {**os.environ, **(env or {})}
        unset_vars = [name for name, value in env_vars.items() if value is None]
        poetry_env = venv.get_env_vars(
            {name: value for name, value in env_vars.items() if value is not None}
        )
        for name in unset_vars:
            poetry_env.pop(name, None)

        cmd = (venv.resolve_executable("python"), "-m", "poetry", *args)
        print("Poetry cmd:", cmd[0])
        poetry_proc = Popen(
            cmd,
            env=poetry_env,
            stdout=PIPE,
            stderr=PIPE,
            cwd=cwd,
        )
        poetry_out, poetry_err = poetry_proc.communicate()
        result = PoeTestRunResult(
            invocation=tuple(args),
            code=poetry_proc.returncode,
            path=Path(cwd),
            capture="",
            stdout=poetry_out.decode(errors="ignore").replace("\r\n", "\n"),
            stderr=poetry_err.decode(errors="ignore").replace("\r\n", "\n"),
        )
        print(result)  # when a test fails this is usually useful to debug
        return result

    with use_venv(
        venv_location,
        [
            ".[poetry_plugin]",
            f"./tests/fixtures/packages/poetry-{version}-py3-none-any.whl",
        ],
        require_empty=True,
    ):
        if (smoke_test_result := run_poetry(["--version"], cwd=poe_project_path)).code:
            pytest.skip(
                "Poetry test virtualenv could not be prepared in this environment: "
                + (
                    smoke_test_result.stderr.strip()
                    or smoke_test_result.stdout.strip()
                    or "unknown error"
                )
            )
        yield run_poetry


@pytest.fixture(scope="session")
def run_poetry_1(use_venv, poe_project_path):
    yield from run_poetry(use_venv, poe_project_path, version="1.8.2")


@pytest.fixture(scope="session")
def run_poetry_2(use_venv, poe_project_path):
    yield from run_poetry(use_venv, poe_project_path, version="2.0.0")


@pytest.fixture(scope="session")
def esc_prefix(is_windows):
    """
    When executing on windows it's not necessary to escape the $ for variables
    """
    if is_windows:
        return ""
    return "\\"


@pytest.fixture(scope="session")
def install_into_virtualenv():
    def install_into_virtualenv(location: Path, contents: list[str]):
        venv = Virtualenv(location)
        install_proc = Popen(
            (venv.resolve_executable("pip"), "install", *contents),
            env=venv.get_env_vars(os.environ),
            stdout=PIPE,
            stderr=PIPE,
        )
        install_out, install_err = install_proc.communicate(timeout=120)
        assert install_proc.returncode == 0, (
            f"Failed to install {contents!r} into virtualenv {location}.\n"
            f"stdout:\n{install_out.decode(errors='ignore')}\n"
            f"stderr:\n{install_err.decode(errors='ignore')}"
        )

    return install_into_virtualenv


@pytest.fixture(scope="session")
def use_venv(install_into_virtualenv):
    @contextmanager
    def use_venv(
        location: Path,
        contents: list[str] | None = None,
        require_empty: bool = False,
    ):
        did_exist = location.is_dir()
        assert not require_empty or not did_exist, (
            f"Test requires no directory already exists at {location}, "
            "maybe try delete it and run again"
        )

        try:
            # create new venv
            venv.EnvBuilder(
                symlinks=True,
                with_pip=True,
            ).create(str(location))

            if contents:
                install_into_virtualenv(location, contents)

            yield
        finally:
            # Only cleanup if we actually created it to avoid this fixture being a bit
            # dangerous
            if not did_exist:
                try_rm_dir(location)

    return use_venv


@pytest.fixture(scope="session")
def use_virtualenv(install_into_virtualenv):
    @contextmanager
    def use_virtualenv(
        location: Path,
        contents: list[str] | None = None,
        require_empty: bool = False,
    ):
        did_exist = location.is_dir()
        assert not require_empty or not did_exist, (
            f"Test requires no directory already exists at {location}, "
            "maybe try delete it (via `poe clean`) and try again"
        )
        # virtualenv>=21 writes a PEP 832 .venv redirect file beside a new
        # environment if the parent folder has a pyproject.toml and no .venv yet
        redirect_path = location.parent / ".venv"
        redirect_did_exist = redirect_path.exists() or redirect_path.is_symlink()

        try:
            # create new virtualenv
            virtualenv.cli_run([str(location)])

            if contents:
                install_into_virtualenv(location, contents)

            yield
        finally:
            # Only cleanup if we actually created it to avoid this fixture being a bit
            # dangerous
            if not did_exist:
                try_rm_dir(location)
            if not redirect_did_exist and redirect_path.is_file():
                redirect_path.unlink()

    return use_virtualenv


def try_rm_dir(location: Path):
    try:
        shutil.rmtree(location)
    except:  # noqa: E722
        # The above sometimes files with a Permissions error in CI for Windows
        # No idea why, but maybe this will help
        print("Retrying venv cleanup")
        time.sleep(1)
        try:
            shutil.rmtree(location)
        except:  # noqa: E722
            print(
                "Cleanup failed. You might need to run `poe clean` before tests can be "
                "run again."
            )


@pytest.fixture
def deeply_nested_tasks():
    """
    Return a function that generates task definitions that nest `depth` levels of
    sequence, ref and parallel tasks within each other, from level0 at the outermost
    to the innermost task definition given.
    """

    def deeply_nested_tasks(depth: int, innermost: str) -> str:
        task_defs = [
            'sequence = ["level{}"]',
            'ref = "level{}"',
            'parallel = ["level{}"]',
        ]
        return "\n".join(
            [
                *(
                    f"[tool.poe.tasks.level{index}]\n"
                    + task_defs[index % len(task_defs)].format(index + 1)
                    for index in range(depth)
                ),
                f"[tool.poe.tasks.level{depth}]\n{innermost}",
            ]
        )

    return deeply_nested_tasks


@pytest.fixture
def temp_pyproject(tmp_path):
    """Return function which generates pyproject.toml with the given content"""

    def generator(project_tmpl: str):
        with open(tmp_path / "pyproject.toml", "w") as fp:
            fp.write(project_tmpl)

        return tmp_path

    return generator


@pytest.fixture
def output_holder_pid_file(tmp_path):
    """
    Return a path for poe_test_hold_output to record the detached process it leaves
    holding output open, which is killed after the test if it's still running.
    """
    pid_file = tmp_path / "output_holder.pid"
    yield pid_file
    # The holder removes its pid file as it exits, which may be while this reads it
    with suppress(OSError):
        if pid := pid_file.read_text().strip():
            os.kill(int(pid), getattr(signal, "SIGKILL", signal.SIGTERM))


class FakeSubprocess:
    """
    A stand-in for an asyncio subprocess, which has either exited with the given
    returncode, or runs until told to exit.
    """

    def __init__(self, returncode: int | None = None):
        self.pid = 12345
        self.returncode = returncode
        self.signals_sent: list[int] = []
        self._exited = asyncio.Event()
        if returncode is not None:
            self._exited.set()

    def exit(self, returncode: int):
        self.returncode = returncode
        self._exited.set()

    async def wait(self):
        await self._exited.wait()
        return self.returncode

    def send_signal(self, sig: int):
        self.signals_sent.append(sig)


class FakePoeProcess(PoeProcess):
    """
    A PoeProcess for a FakeSubprocess, which records requests to stop it instead of
    sending signals, so that tests can never signal a real process. It exits as if
    killed by the corresponding signal when it gets the request given as stops_on.
    If group_stops_on is given, processes it left in its group run until that request.
    """

    exit_codes = {"interrupt": -2, "terminate": -15, "kill": -9}

    def __init__(
        self,
        returncode: int | None = None,
        stops_on: str = "interrupt",
        group_stops_on: str | None = None,
    ):
        super().__init__(cast("Any", FakeSubprocess(returncode)))
        self.stop_requests: list[str] = []
        self._stops_on = stops_on
        # If given, the request that stops what the process leaves in its group
        self._group_stops_on = group_stops_on
        self._group_running = group_stops_on is not None

    def exit(self, returncode: int):
        self._process.exit(returncode)

    def interrupt(self):
        self._request_stop("interrupt")

    def terminate(self):
        self._request_stop("terminate")

    def kill(self):
        self._request_stop("kill")

    def is_running(self) -> bool:
        return self.returncode is None or self._group_running

    def signal_group(self, sig: int):
        raise AssertionError("A fake process must not be signalled")

    def _request_stop(self, request: str):
        self.stop_requests.append(request)
        if request == self._stops_on:
            self.exit(self.exit_codes[request])
        if request == self._group_stops_on:
            self._group_running = False


@pytest.fixture
def fake_subprocess():
    """
    Return a function that creates a FakeSubprocess, for wrapping in a real PoeProcess
    whose OS level calls are patched out.
    """
    return FakeSubprocess


@pytest.fixture
def fake_poe_process():
    """
    Return a function that creates a FakePoeProcess.
    """
    return FakePoeProcess
