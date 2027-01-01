"""
Exercise result files and CLI status without invoking a model.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

import run_evals


@pytest.mark.parametrize(
    ("expectations", "response", "summary", "mark"),
    [
        pytest.param(
            [
                "Response recommends using poe test",
                "Response includes a lint task definition",
                "Response explains why the change is useful",
            ],
            "Run poe test.",
            {"passed": 1, "failed": 1, "manual": 1, "total": 2, "pass_rate": 0.5},
            "✗",
            id="mixed-results",
        ),
        pytest.param(
            ["Response explains why the change is useful"],
            "It is useful.",
            {"passed": 0, "failed": 0, "manual": 1, "total": 0, "pass_rate": None},
            "?",
            id="manual-only",
        ),
        pytest.param(
            ["Response recommends using poe test"],
            "Run poe test.",
            {"passed": 1, "failed": 0, "manual": 0, "total": 1, "pass_rate": 1.0},
            "✓",
            id="all-passed",
        ),
    ],
)
def test_run_one_writes_scores_for_checked_expectations(
    tmp_path, monkeypatch, capsys, expectations, response, summary, mark
):
    projects = []

    def fake_run_claude(prompt, cwd, model):
        assert prompt == "Test prompt"
        assert model == "test-model"
        assert (cwd / ".claude/skills/poethepoet/SKILL.md").is_file()
        projects.append(cwd)
        return {"result": response}

    monkeypatch.setattr(run_evals, "run_claude", fake_run_claude)
    result = run_evals.run_one(
        {
            "id": 99,
            "prompt": "Test prompt",
            "fixture": "poe_project",
            "expectations": expectations,
        },
        with_skill=True,
        replica=2,
        model="test-model",
        results_dir=tmp_path,
        verbose=True,
    )
    output_dir = tmp_path / "eval-99/with_skill/replica-2"
    grading = json.loads((output_dir / "grading.json").read_text())
    assert grading["summary"] == summary
    assert {item["text"] for item in grading["expectations"]} == set(expectations)
    assert json.loads((output_dir / "response.json").read_text()) == {
        "result": response
    }
    assert result == {
        "eval_id": 99,
        "with_skill": True,
        "replica": 2,
        "passed": summary["passed"],
        "total": summary["total"],
        "error": None,
    }
    assert run_evals._mark(result) == mark
    output = capsys.readouterr().out
    assert all(expectation in output for expectation in expectations)
    assert len(projects) == 1
    assert not projects[0].parent.exists()


@pytest.mark.parametrize(
    ("responses", "checked", "exit_code", "mark"),
    [
        pytest.param([{"result": "poe test"}], True, 0, "✓", id="pass"),
        pytest.param([{"result": "I cannot help."}], True, 1, "✗", id="failed-check"),
        pytest.param(
            [{"result": "poe test", "error": "model failed"}],
            True,
            1,
            "✗",
            id="error-despite-passing-text",
        ),
        pytest.param(
            [{"result": "", "error": "timed out"}],
            False,
            1,
            "✗",
            id="error-without-checks",
        ),
        pytest.param(
            [{"result": "Requires human judgment"}], False, 0, "?", id="manual-only"
        ),
        pytest.param(
            [{"result": "I cannot help."}, {"result": "poe test"}],
            True,
            1,
            "✗",
            id="failure-before-success",
        ),
    ],
)
def test_cli_reports_failure_or_ungraded_results(
    tmp_path, monkeypatch, capsys, responses, checked, exit_code, mark
):
    # Keep setup, grading, output files, aggregation and exit handling real.
    # Only the external model call and filesystem destinations are replaced.
    expectation = (
        "Response explains why the change is useful"
        if not checked
        else "Response recommends using poe test"
    )
    corpus = tmp_path / "evals.json"
    corpus.write_text(
        json.dumps(
            {
                "evals": [
                    {
                        "id": 99,
                        "prompt": "Test prompt",
                        "fixture": "poe_project",
                        "expectations": [expectation],
                    }
                ]
            }
        )
    )
    monkeypatch.setattr(run_evals, "_EVALS_PATH", corpus)
    monkeypatch.setattr(run_evals, "_PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(run_evals, "_RESULTS_DIR", tmp_path / "results")
    model_responses = iter(responses)
    monkeypatch.setattr(
        run_evals, "run_claude", lambda *args, **kwargs: next(model_responses)
    )

    if exit_code:
        with pytest.raises(SystemExit) as error:
            run_evals.main(evals=[99], replicas=len(responses), no_baseline=True)
        assert error.value.code == exit_code
    else:
        assert (
            run_evals.main(evals=[99], replicas=len(responses), no_baseline=True)
            is None
        )

    output = capsys.readouterr().out
    assert f"{mark}  eval-99" in output
    for response in responses:
        if response.get("error"):
            assert response["error"] in output
    assert list(model_responses) == []
    grading = json.loads(
        (tmp_path / "results/eval-99/with_skill/grading.json").read_text()
    )
    assert grading["summary"]["total"] == (0 if not checked else 1)


def test_run_one_cleans_up_after_model_exception(tmp_path, monkeypatch):
    projects = []

    def fail_model(prompt, cwd, model):
        projects.append(cwd)
        raise RuntimeError("model invocation failed")

    monkeypatch.setattr(run_evals, "run_claude", fail_model)
    with pytest.raises(RuntimeError, match="model invocation failed"):
        run_evals.run_one(
            {"id": 99, "prompt": "Test prompt"},
            with_skill=False,
            replica=1,
            model=None,
            results_dir=tmp_path,
        )
    assert len(projects) == 1
    assert not projects[0].parent.exists()


def test_run_one_grades_written_configuration(tmp_path, monkeypatch):
    eval_def = next(
        item
        for item in json.loads(run_evals._EVALS_PATH.read_text())["evals"]
        if item["id"] == 3
    )
    replacement = 'sequence = [{ parallel = ["lint", "types"] }, "test"]'

    def edit_project(prompt, cwd, model):
        config_path = cwd / "pyproject.toml"
        original = config_path.read_text()
        updated = original.replace('sequence = ["lint", "types", "test"]', replacement)
        assert updated != original
        config_path.write_text(updated)
        return {"result": ""}

    monkeypatch.setattr(run_evals, "run_claude", edit_project)
    result = run_evals.run_one(
        eval_def,
        with_skill=False,
        replica=1,
        model=None,
        results_dir=tmp_path,
    )
    output_dir = tmp_path / "eval-3/without_skill"
    assert replacement in (output_dir / "project_files.txt").read_text()
    grading = json.loads((output_dir / "grading.json").read_text())
    assert all(item["passed"] is True for item in grading["expectations"])
    assert result["passed"] == result["total"] == len(eval_def["expectations"])
