import sys
from io import StringIO
from pathlib import Path

import pytest

from poethepoet import __version__
from poethepoet.skills import install

BUNDLED_SKILL = Path(install.__file__).parent / "poethepoet"


def read_tree(root: Path):
    return {
        path.relative_to(root): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file()
    }


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    """
    A directory containing an empty project directory and an empty home directory
    """
    for dir_name in ("home", "project"):
        tmp_path.joinpath(dir_name).mkdir()
    for home_var in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(home_var, str(tmp_path / "home"))
    assert Path.home() == tmp_path / "home"
    return tmp_path


@pytest.fixture
def install_skill(run_poe_main, workspace, monkeypatch):
    """
    Run `poe _install_skill` from the project directory with the given lines as input
    """

    def install_skill(*cli_args: str, answers: str = ""):
        monkeypatch.setattr(sys, "stdin", StringIO(answers))
        return run_poe_main("_install_skill", *cli_args, cwd=workspace / "project")

    return install_skill


@pytest.fixture
def existing_skill(workspace):
    """
    Create an installed skill with the given version
    """

    def existing_skill(version: str | None):
        skill_path = workspace / "project" / "skills" / "poethepoet"
        skill_path.mkdir(parents=True)
        skill_path.joinpath("SKILL.md").write_text("old skill")
        skill_path.joinpath("old.md").write_text("file that no longer exists")
        if version:
            skill_path.joinpath("version.txt").write_text(f"{version}\n")
        return skill_path

    return existing_skill


def test_install_to_given_directory(install_skill, workspace):
    result = install_skill("skills")
    assert result.code == 0
    skill_path = workspace / "project" / "skills" / "poethepoet"
    assert read_tree(skill_path) == read_tree(BUNDLED_SKILL)


@pytest.mark.parametrize(
    ("existing_dirs", "expected_dir"),
    [
        (["home/.claude", "project/.codex"], "project/.codex/skills"),
        (["home/.pi/agent", "home/.agents"], "home/.pi/agent/skills"),
        (["home/.agents"], "home/.agents/skills"),
    ],
    ids=["project_before_home", "home", "home_agents"],
)
def test_install_to_detected_directory(
    install_skill, workspace, existing_dirs, expected_dir
):
    for existing_dir in existing_dirs:
        workspace.joinpath(existing_dir).mkdir(parents=True)

    result = install_skill("--upgrade")
    assert result.code == 0
    installed = [path.parent for path in workspace.rglob("SKILL.md")]
    assert installed == [workspace / expected_dir / "poethepoet"]


@pytest.mark.parametrize(
    ("answers", "expected_dir"),
    [
        ("\n", "project/.claude/skills"),
        ("n\nother\n", "project/other"),
        ("./other\n", "project/other"),
    ],
    ids=["confirm", "decline_and_enter_path", "enter_path"],
)
def test_prompt_for_directory(install_skill, workspace, answers, expected_dir):
    workspace.joinpath("project", ".claude").mkdir()
    result = install_skill(answers=answers)
    assert result.code == 0
    installed = [path.parent for path in workspace.rglob("SKILL.md")]
    assert installed == [workspace / expected_dir / "poethepoet"]


def test_upgrade_without_detected_directory(install_skill, workspace):
    result = install_skill("--upgrade")
    assert result.code == 1
    assert "Could not detect a skills directory" in result.stdout + result.stderr
    assert not list(workspace.rglob("SKILL.md"))


@pytest.mark.parametrize(
    ("existing_version", "is_replaced"),
    [("0.9.0", True), (None, True), (__version__, False), ("999.0.0", False)],
)
def test_upgrade_only_replaces_older_versions(
    install_skill, existing_skill, existing_version, is_replaced
):
    skill_path = existing_skill(existing_version)
    old_tree = read_tree(skill_path)

    assert install_skill("skills", "--upgrade").code == 0
    new_tree = read_tree(BUNDLED_SKILL) if is_replaced else old_tree
    assert read_tree(skill_path) == new_tree


@pytest.mark.parametrize(
    ("existing_version", "answer", "is_replaced"),
    [
        ("0.9.0", "", True),
        ("0.9.0", "n", False),
        (__version__, "", False),
        (__version__, "y", True),
        ("999.0.0", "", False),
        ("999.0.0", "y", True),
        (None, "", False),
        (None, "y", True),
    ],
)
def test_confirm_before_replacing_existing_skill(
    install_skill, existing_skill, existing_version, answer, is_replaced
):
    """
    Replacing it is only the default answer if that upgrades it
    """
    skill_path = existing_skill(existing_version)
    old_tree = read_tree(skill_path)

    assert install_skill("skills", answers=f"{answer}\n").code == 0
    new_tree = read_tree(BUNDLED_SKILL) if is_replaced else old_tree
    assert read_tree(skill_path) == new_tree
