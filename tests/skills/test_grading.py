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
    assert [result["passed"] for result in results] == [None, True, True]


def test_result_annotation_with_a_value_is_not_exempt():
    """
    A quoted form shown producing the value is a recommendation.
    """
    text = "Quote it:\n```\nexpr = \"'${STAGE}'\"    →  prod\n```\n"
    assert _is_labeled_counter_example(text, FORBIDDEN) is False


def test_eval_6_requires_the_unquoted_form():
    """
    An answer that never shows ``expr = "${STAGE}"`` doesn't confirm it.
    """
    response = "You don't need any quotes, poe handles it for you.\n"
    results = grade(response, _expectations(6))
    assert results[1]["passed"] is False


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
    assert grade(response, _expectations(6))[1]["passed"] is expected


def _expectations(eval_id: int) -> list[str]:
    evals_path = Path(__file__).parent / "evals.json"
    evals = json.loads(evals_path.read_text(encoding="utf-8"))["evals"]
    return next(item["expectations"] for item in evals if item["id"] == eval_id)


def test_refusal_does_not_pass_checked_expectations():
    """
    A refusal must not satisfy any positive programmatic check for evals 2 and 3
    (negative "does not" checks trivially pass).
    """
    for eval_id in (2, 3):
        results = grade("I can't help with that.", _expectations(eval_id))
        positive = [
            result
            for result in results
            if not result["text"].startswith("Response does not")
        ]
        assert not any(result["passed"] is True for result in positive), (
            eval_id,
            results,
        )


SWITCH = (
    'control.expr = "_target"\n'
    'args = ["_target"]\n'
    "\n"
    "[[tool.poe.tasks.deploy.switch]]\n"
    'case = "dev"\n'
)


@pytest.mark.parametrize(
    ("eval_id", "response", "expected"),
    [
        (1, "`poe`, then `poe test -k 'config'`", [True, True, True, True]),
        (1, "`poe`, then `poe test -- -k config`", [True, True, True, False]),
        (2, "`poe lint --fix` (not `poe lint -- --fix`)", [False, None, False, True]),
        (6, "\nexpr = \"'${STAGE}'\"  # the string __env.STAGE", [None, False, True]),
        (7, "", [False, True]),
        (7, f'Not `expr = "${{_target}}"`:\n{SWITCH}', [True, True]),
        (7, f'{SWITCH}sequence = ["a"]\nargs = ["_target"]', [True, False]),
        (7, f'{SWITCH}```\nOn the switch:\n```\nargs = ["_target"]', [True, True]),
    ],
)
def test_grading_of_answers(eval_id: int, response: str, expected: list[bool | None]):
    results = grade(response, _expectations(eval_id))
    assert [result["passed"] for result in results] == expected


def test_unmatched_expectation_needs_manual_review():
    result = _check("anything", "Response explains something qualitative")
    assert result["passed"] is None


def test_inline_control_with_env_template_fails_eval_7():
    response = (
        "```toml\n"
        "[tool.poe.tasks.deploy]\n"
        'control = { expr = "${_target}" }\n'
        'args = [{ name = "_target", positional = true }]\n'
        "```\n"
    )
    results = grade(response, _expectations(7))
    assert results[0]["passed"] is False


def test_args_on_case_task_fails_eval_7():
    response = (
        "```toml\n"
        "[tool.poe.tasks.deploy]\n"
        'control.expr = "_target"\n'
        "\n"
        "[[tool.poe.tasks.deploy.switch]]\n"
        'case = "dev"\n'
        'cmd = "deploy dev"\n'
        'args = ["_target"]\n'
        "```\n"
    )
    results = grade(response, _expectations(7))
    assert results[0]["passed"] is True
    assert results[1]["passed"] is False


def test_lint_dash_dash_fix_fails_eval_2():
    response = (
        "```toml\n"
        "[tool.poe.tasks.lint]\n"
        'cmd = "ruff check ."\n'
        'help = "Lint"\n'
        "```\n"
        "Then run `poe lint -- --fix`.\n"
    )
    results = grade(response, _expectations(2))
    assert [result["passed"] for result in results] == [True, None, True, False]


def test_unchanged_fixture_files_are_not_graded(tmp_path):
    project = tmp_path / "project"
    shutil.copytree(Path(__file__).parent / "fixtures" / "uv_with_test", project)
    assert read_project_files(project, "uv_with_test") == ""
    with (project / "pyproject.toml").open("a") as config_file:
        config_file.write('\n[tool.poe.tasks.lint]\ncmd = "ruff check ."\n')
    assert "tool.poe.tasks.lint" in read_project_files(project, "uv_with_test")
