"""
Mutation testing: apply each mutator to every node of some valid seed configs, and
check that the runtime and the generated JSON Schema agree on whether the resulting
config is valid.

This complements the hand written cases in fixtures/invalid by covering the generic
errors (wrong type, missing field, unknown key) for every option used in the seeds.
"""

from __future__ import annotations

import copy
import json
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from jsonschema import Draft7Validator

from poethepoet.app import PoeThePoet
from poethepoet.exceptions import PoeException
from poethepoet.helpers.eventloop import run_async
from poethepoet.schema import build_schema

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

SEEDS = {
    path.stem: tomllib.loads(path.read_text())["tool"]["poe"]
    for path in sorted((Path(__file__).parent / "fixtures" / "seeds").glob("*.toml"))
}

# Errors for rules that the schema intentionally doesn't enforce
RUNTIME_ONLY_ERRORS = (
    # A table with no known task key might be of a task type added in a newer version
    "exactly one task key",
    # JSON Schema can't express rules about how different values relate to each other
    "unknown task",
    "does not match type",
    "not included in the configured choices",
    "more than one default case",
    # The schema doesn't restrict the format of argument names
    "not a valid 'identifier'",
)


def delete_node(parent: Any, key: str | int) -> bool:
    del parent[key]
    return True


def change_type(parent: Any, key: str | int) -> bool:
    """
    Replace a scalar with one of a different type
    """
    if isinstance(parent[key], dict | list):
        return False
    parent[key] = 9999 if isinstance(parent[key], str) else "wrong type"
    return True


def add_unknown_key(parent: Any, key: str | int) -> bool:
    if not isinstance(parent[key], dict):
        return False
    parent[key]["__unknown_key__"] = 9999
    return True


def iter_paths(node: Any, path: tuple[str | int, ...] = ()) -> Iterator[tuple]:
    items = (
        node.items()
        if isinstance(node, dict)
        else enumerate(node)
        if isinstance(node, list)
        else ()
    )
    for key, value in items:
        yield (*path, key)
        yield from iter_paths(value, (*path, key))


def mutate(seed: dict, path: tuple, mutator: Callable[[Any, Any], bool]) -> dict | None:
    result = parent = copy.deepcopy(seed)
    for key in path[:-1]:
        parent = parent[key]
    return result if mutator(parent, path[-1]) else None


def get_runtime_error(config: dict, project_dir: Path) -> str | None:
    """
    Load and validate the config like PoeThePoet does before running any task. Errors
    other than PoeException are not caught, because the user would get a traceback.
    """
    (project_dir / "poe_tasks.json").write_text(json.dumps(config))
    poe = PoeThePoet(cwd=project_dir, config_name="poe_tasks.json")
    try:
        run_async(poe.config.load(target_path=project_dir))
        poe.config.validate_groups()
        for task_spec in poe.task_specs.load_all():
            task_spec.validate(poe.config, poe.task_specs)
    except PoeException as error:
        return f"{error} {error.__cause__ or ''}"
    return None


@pytest.fixture(scope="module")
def validator() -> Draft7Validator:
    return Draft7Validator(build_schema())


@pytest.mark.parametrize("seed_name", SEEDS)
def test_seed_is_valid(seed_name: str, validator: Draft7Validator, tmp_path: Path):
    assert get_runtime_error(SEEDS[seed_name], tmp_path) is None
    validator.validate(SEEDS[seed_name])


@pytest.mark.parametrize(
    "mutated_config",
    [
        pytest.param(
            mutated, id=f"{mutator.__name__}-{seed_name}.{'.'.join(map(str, path))}"
        )
        for seed_name, seed in SEEDS.items()
        for path in iter_paths(seed)
        for mutator in (delete_node, change_type, add_unknown_key)
        if (mutated := mutate(seed, path, mutator)) is not None
    ],
)
def test_runtime_and_schema_agree_on_mutated_config(
    mutated_config: dict, validator: Draft7Validator, tmp_path: Path
):
    runtime_error = get_runtime_error(mutated_config, tmp_path)
    schema_error = next(validator.iter_errors(mutated_config), None)
    if runtime_error is None:
        assert schema_error is None
    elif not any(rule in runtime_error for rule in RUNTIME_ONLY_ERRORS):
        assert schema_error, f"Schema accepts config rejected with: {runtime_error}"
