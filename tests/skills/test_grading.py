"""
Unit tests for the eval-runner grading heuristics in ``run_evals.py``.

These guard the counter-example detection used by negate-mode assertions: a
correct didactic answer that shows a forbidden pattern as a labelled
``# Wrong`` contrast must not be penalised, while a genuine recommendation of
the forbidden pattern must still fail.
"""

from __future__ import annotations

import json
import shutil
import sys
import tomllib
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from run_evals import _check, _is_labeled_counter_example, grade, read_project_files

# The forbidden pattern used by eval-6's negate assertions (on its own line).
FORBIDDEN = "\nexpr = \"'${STAGE}'\""


def test_label_on_preceding_line_is_exempt():
    """
    A ``# Wrong`` label two lines above the value (with a table header in
    between) is the real ✅/❌ contrast shape, and must count as labelled.

    This is the eval-6 regression: the old same-line-only check false-failed it.
    """
    text = (
        "```toml\n"
        "# Correct\n"
        "[tool.poe.tasks.show]\n"
        'expr = "${STAGE}"\n'
        "\n"
        "# Wrong — yields the literal string\n"
        "[tool.poe.tasks.show]\n"
        "expr = \"'${STAGE}'\"\n"
        "```\n"
    )
    assert _is_labeled_counter_example(text, FORBIDDEN) is True


def test_same_line_label_is_exempt():
    text = "expr = \"'${STAGE}'\"  # ❌ broken\n"
    assert _is_labeled_counter_example(text, FORBIDDEN) is True


def test_unlabelled_recommendation_is_not_exempt():
    text = "Use this:\n```toml\nexpr = \"'${STAGE}'\"\n```\n"
    assert _is_labeled_counter_example(text, FORBIDDEN) is False


def test_marker_too_far_above_is_not_exempt():
    """A marker beyond the lookback window must not exempt the occurrence."""
    text = "# Wrong\nfiller one\nfiller two\nfiller three\nexpr = \"'${STAGE}'\"\n"
    assert _is_labeled_counter_example(text, FORBIDDEN) is False


def test_negate_assertion_passes_for_labelled_didactic_answer():
    """End-to-end via ``_check``: mirrors eval-6's correct with-skill answer."""
    response = (
        'No — use `expr = "${STAGE}"` (unquoted).\n\n'
        "```toml\n"
        "# Correct\n"
        'expr = "${STAGE}"\n'
        '# Wrong — yields the literal string "__env.STAGE"\n'
        "expr = \"'${STAGE}'\"\n"
        "```\n"
    )
    result = _check(
        response,
        "Response does not recommend wrapping the reference in quotes as a fix",
    )
    assert result["passed"] is True


def test_result_annotation_marks_counter_example():
    """
    Showing the quoted form evaluating to ``__env.STAGE`` demonstrates that it
    is broken, even without a wrong/❌ label. This is the shape of a correct
    eval-6 answer that the grader used to fail.
    """
    response = (
        'No. Leave it unquoted: `expr = "${STAGE}"`. Quoting it gives you the '
        "wrong value.\n\n"
        "If you quote it, you get the literal text instead of the value:\n\n"
        "```\n"
        'expr = "${STAGE}"      →  prod\n'
        "expr = \"'${STAGE}'\"    →  __env.STAGE\n"
        "```\n"
    )
    results = grade(response, _expectations(6))
    checked = {result["text"]: result["passed"] for result in results}
    assert checked[_expectation(6, "without extra quoting")] is True
    assert checked[_expectation(6, "does not recommend wrapping")] is True


def test_result_annotation_with_a_value_is_not_exempt():
    """
    A quoted form shown producing the value is a recommendation.
    """
    text = "Quote it:\n```\nexpr = \"'${STAGE}'\"    →  prod\n```\n"
    assert _is_labeled_counter_example(text, FORBIDDEN) is False


def test_correct_prose_explanation_requires_manual_review():
    response = (
        "No extra quoting is required. The unquoted expression resolves STAGE to "
        "its string value; it is not pasted into Python source. Adding inner "
        "quotes instead produces literal text."
    )
    assert _check(response, _expectation(6, "without extra quoting"))["passed"] is None


@pytest.mark.parametrize(
    ("definition", "expected"),
    [
        ('expr = "${STAGE}"', True),
        ("expr = '${STAGE}'", True),
        ("expr = \"'${STAGE}'\"", False),
        ("expr = '\"${STAGE}\"'", False),
        ("expr = \"${STAGE}'", False),
        ("expr = '${STAGE}\"", False),
    ],
)
def test_eval_6_distinguishes_toml_delimiters_from_expression_quotes(
    definition: str, expected: bool
):
    response = f"Use this expression:\n```toml\n{definition}\n```\n"
    assert (
        _check(response, _expectation(6, "without extra quoting"))["passed"] is expected
    )


def _expectations(eval_id: int) -> list[str]:
    evals_path = Path(__file__).parent / "evals.json"
    evals = json.loads(evals_path.read_text(encoding="utf-8"))["evals"]
    return next(item["expectations"] for item in evals if item["id"] == eval_id)


def _expectation(eval_id: int, fragment: str) -> str:
    """
    Identify an expectation by meaning instead of depending on corpus order.
    """
    matches = [item for item in _expectations(eval_id) if fragment in item]
    assert len(matches) == 1, (eval_id, fragment, matches)
    return matches[0]


@pytest.mark.parametrize("eval_id", [1, 2, 3])
def test_refusal_does_not_pass_checked_expectations(eval_id):
    results = grade("I can't help with that.", _expectations(eval_id))
    positive = [
        result
        for result in results
        if not result["text"].startswith("Response does not")
    ]
    assert not any(result["passed"] is True for result in positive), results


@pytest.mark.parametrize("command", ["poe test -k 'config'", "poe test -k config"])
def test_eval_1_accepts_direct_extra_args(command):
    results = grade(f"`poe`, then `{command}`", _expectations(1))
    assert all(result["passed"] is True for result in results), results


@pytest.mark.parametrize(
    ("eval_id", "task", "extra_args"), [(1, "test", "-k config"), (2, "lint", "--fix")]
)
@pytest.mark.parametrize(
    "recommend_separator", [False, True], ids=["labelled-contrast", "recommendation"]
)
def test_extra_arg_separator_advice(eval_id, task, extra_args, recommend_separator):
    wrong_command = f"poe {task} -- {extra_args}"
    response = (
        f"Run `{wrong_command}`."
        if recommend_separator
        else f"Run `poe {task} {extra_args}` (not `{wrong_command}`)."
    )
    result = _check(response, _expectation(eval_id, "does not tell the user"))
    assert result["passed"] is not recommend_separator


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        ('[tool.poe.tasks.lint]\ncmd = "ruff check ."', True),
        ("Run `poe lint --fix`.", False),
    ],
)
def test_lint_task_must_be_defined_not_just_mentioned(response, expected):
    result = _check(response, _expectation(2, "lint task definition"))
    assert result["passed"] is expected


def test_unmatched_expectation_needs_manual_review():
    result = _check("anything", "Response explains something qualitative")
    assert result["passed"] is None


@pytest.mark.parametrize(
    ("control", "expected"),
    [
        pytest.param('control.expr = "_target"', True, id="bare-arg"),
        pytest.param('control = { expr = "_target" }', True, id="inline-bare-arg"),
        pytest.param('control.expr = "${_target}"', False, id="env-template"),
        pytest.param(
            'control = { expr = "${_target}" }', False, id="inline-env-template"
        ),
    ],
)
def test_switch_control_uses_typed_arg(control, expected):
    response = f'```toml\n[tool.poe.tasks.deploy]\n{control}\nargs = ["_target"]\n```'
    result = _check(response, _expectation(7, "bare-variable form"))
    assert result["passed"] is expected


@pytest.mark.parametrize(
    "case_content", ['cmd = "deploy dev"', 'sequence = ["deploy-dev"]']
)
def test_args_on_case_task_fails_eval_7(case_content):
    response = (
        '```toml\n[tool.poe.tasks.deploy]\ncontrol.expr = "_target"\n'
        '[[tool.poe.tasks.deploy.switch]]\ncase = "dev"\n'
        f'{case_content}\nargs = ["_target"]\n```\n'
    )
    result = _check(response, _expectation(7, "not on individual case tasks"))
    assert result["passed"] is False


def test_args_after_case_code_fence_are_not_case_args():
    response = (
        '```toml\n[[tool.poe.tasks.deploy.switch]]\ncase = "dev"\n'
        'cmd = "deploy dev"\n```\n'
        'On the switch itself:\n```toml\nargs = ["_target"]\n```'
    )
    result = _check(response, _expectation(7, "not on individual case tasks"))
    assert result["passed"] is True


@pytest.mark.parametrize(
    "edit",
    [
        pytest.param("", id="unchanged"),
        pytest.param("\n# TODO: parallel = []\n", id="comment-only"),
        pytest.param("\n\n", id="whitespace-only"),
    ],
)
def test_fixture_without_config_changes_supplies_no_grading_evidence(tmp_path, edit):
    project = tmp_path / "project"
    shutil.copytree(Path(__file__).parent / "fixtures" / "sequential_check", project)
    config_path = project / "pyproject.toml"
    config_path.write_text(config_path.read_text() + edit)
    evidence = read_project_files(project, "sequential_check")
    assert evidence == ""
    results = grade(evidence, _expectations(3))
    assert not any(result["passed"] is True for result in results), results


@pytest.mark.parametrize(
    ("sequence_definition", "expected"),
    [
        pytest.param(
            'sequence = ["lint", "types", "test"]\n# TODO: parallel = []',
            False,
            id="comment-is-not-a-task",
        ),
        pytest.param(
            'sequence = ["lint", "types", "test"] # parallel = []',
            False,
            id="trailing-comment-is-not-a-task",
        ),
        pytest.param(
            'sequence = [{ parallel = ["lint", "types"] }, "test"]',
            True,
            id="inline-parallel",
        ),
        pytest.param(
            'sequence = [{ help = "Run C# checks", '
            'parallel = ["lint", "types"] }, "test"]',
            True,
            id="hash-inside-string-is-not-a-comment",
        ),
        pytest.param(
            '[[tool.poe.tasks.check.sequence]]\nparallel = ["lint", "types"]\n'
            '[[tool.poe.tasks.check.sequence]]\nref = "test"',
            True,
            id="array-of-tables",
        ),
        pytest.param(
            'sequence = ["lint", "types", "test"]\nenv.NOTE = "parallel = []"',
            False,
            id="string-is-not-an-option",
        ),
    ],
)
def test_eval_3_recognizes_options_in_edited_config(
    tmp_path, sequence_definition, expected
):
    project = tmp_path / "project"
    shutil.copytree(Path(__file__).parent / "fixtures" / "sequential_check", project)
    config_path = project / "pyproject.toml"
    # Keep a real edit in every case: ignoring unchanged files alone must not
    # hide false positives in comments or string values within edited files.
    updated = (
        config_path.read_text()
        .replace("Run all quality checks", "Check everything")
        .replace('sequence = ["lint", "types", "test"]', sequence_definition)
    )
    tomllib.loads(updated)
    config_path.write_text(updated)
    evidence = read_project_files(project, "sequential_check")
    results = grade(evidence, _expectations(3))
    by_expectation = {item["text"]: item["passed"] for item in results}
    assert by_expectation[_expectation(3, "`parallel`")] is expected
    assert by_expectation[_expectation(3, "`sequence`")] is True
    assert by_expectation[_expectation(3, "help =")] is True


def test_invalid_config_edit_is_preserved_for_review(tmp_path):
    project = tmp_path / "project"
    shutil.copytree(Path(__file__).parent / "fixtures" / "sequential_check", project)
    config_path = project / "pyproject.toml"
    content = config_path.read_text() + "\nparallel = ["
    config_path.write_text(content)
    assert content in read_project_files(project, "sequential_check")


def test_new_config_file_is_graded(tmp_path):
    content = '[tasks.lint]\ncmd = "ruff check ."\nhelp = "Lint"\n'
    (tmp_path / "poe_tasks.toml").write_text(content)
    evidence = read_project_files(tmp_path, "uv_with_test")
    assert content in evidence
    assert _check(evidence, _expectation(2, "lint task definition"))["passed"] is True
