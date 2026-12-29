import shutil
import subprocess

import pytest


def test_run_from_subdirectory(run_poe, temp_pyproject):
    """
    Poe finds the project it is run within, and runs tasks from the project root with
    POE_PWD set to the directory that poe was run from
    """
    project_path = temp_pyproject("""
        [tool.poe.tasks]
        show-paths = 'poe_test_echo "${POE_ROOT} ${POE_PWD}"'
        show-cwd = "poe_test_pwd"
        """)
    subdirectory = project_path / "src" / "app"
    subdirectory.mkdir(parents=True)

    result = run_poe("show-paths", cwd=subdirectory)
    assert result.stdout == f"{project_path} {subdirectory}\n"
    result = run_poe("show-cwd", cwd=subdirectory)
    assert result.stdout == f"{project_path}\n"


@pytest.fixture
def submodule_project(tmp_path):
    """
    A project in a git repo that is a submodule of the repo at tmp_path
    """
    if not shutil.which("git"):
        pytest.skip("git is not available")

    project_path = tmp_path / "libs" / "sub"
    project_path.mkdir(parents=True)
    commit_id = "1" * 40
    for args in (
        ["init", "--quiet", str(tmp_path)],
        ["init", "--quiet", str(project_path)],
        # What `git submodule add` records in the index of the outer repo
        ["update-index", "--add", "--cacheinfo", f"160000,{commit_id},libs/sub"],
    ):
        subprocess.run(["git", *args], cwd=tmp_path, check=True)

    project_path.joinpath("pyproject.toml").write_text("""
        [tool.poe]
        include = "${POE_GIT_ROOT}/shared.toml"
        envfile = "${POE_GIT_ROOT}/shared.env"
        [tool.poe.tasks]
        show-git-vars = 'poe_test_echo "${POE_GIT_DIR} ${POE_GIT_ROOT}"'
        """)
    tmp_path.joinpath("shared.env").write_text("GREETING=hello\n")
    tmp_path.joinpath("shared.toml").write_text("""
        [tool.poe.tasks]
        greet = "poe_test_echo ${GREETING} from the main repo"
        """)
    return project_path


def test_git_root_of_submodule_is_main_repo(run_poe, submodule_project, tmp_path):
    result = run_poe("show-git-vars", cwd=submodule_project)
    assert result.stdout == f"{submodule_project} {tmp_path}\n"


def test_include_and_envfile_from_main_repo_of_submodule(run_poe, submodule_project):
    result = run_poe("greet", cwd=submodule_project)
    assert result.stdout == "hello from the main repo\n"
