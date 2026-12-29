"""
Tests for zsh shell completion.

This module tests the zsh completion script generation.
For harness-based E2E tests, see test_zsh_completion_harness.py.
"""

import shutil
import subprocess

import pytest


def test_zsh_completion(run_poe_main):
    result = run_poe_main("_zsh_completion")
    # some lines to stdout and none for stderr
    assert len(result.stdout.split("\n")) > 5
    assert result.stderr == ""
    assert "Error: Unrecognised task" not in result.stdout


class TestZshCompletionScript:
    """Regression tests for zsh completion script structure."""

    def test_has_current_task_detection(self, run_poe_main):
        """Verify script detects current task from command line."""
        result = run_poe_main("_zsh_completion")
        script = result.stdout

        # Should have current_task variable
        assert "current_task=" in script
        # Should scan $words for task name
        assert 'current_task="${words[i]}"' in script

    def test_has_state_machine(self, run_poe_main):
        """Verify script uses _arguments state machine."""
        result = run_poe_main("_zsh_completion")
        script = result.stdout

        # Should have state transitions
        assert "->task" in script
        assert "->args" in script
        # Should handle states with pattern matching (supports multi-state)
        assert '*" task "*' in script
        assert '*" args "*' in script

    def test_task_state_uses_describe(self, run_poe_main):
        """Verify task completion uses _describe with descriptions."""
        result = run_poe_main("_zsh_completion")
        script = result.stdout

        assert "_describe 'task' task_descriptions" in script
        assert "_zsh_describe_tasks" in script

    def test_args_state_calls_describe_task_args(self, run_poe_main):
        """Verify args completion calls _describe_task_args builtin."""
        result = run_poe_main("_zsh_completion")
        script = result.stdout

        assert "_describe_task_args" in script
        assert "$current_task" in script

    def test_args_state_handles_option_types(self, run_poe_main):
        """Verify args completion handles boolean vs value options."""
        result = run_poe_main("_zsh_completion")
        script = result.stdout

        # Should have case for boolean (no value)
        assert "boolean)" in script
        # Should have case for value options
        assert ":value:()" in script

    def test_args_state_has_fallback(self, run_poe_main):
        """Verify args completion falls back to _files."""
        result = run_poe_main("_zsh_completion")
        script = result.stdout

        # Should fallback to files if no args defined
        assert "_files" in script

    def test_skips_global_options_when_task_known(self, run_poe_main):
        """Verify script skips global _arguments when current_task is set."""
        result = run_poe_main("_zsh_completion")
        script = result.stdout

        # Should have conditional that skips _arguments when task is known
        assert 'if [[ -n "$current_task" ]]; then' in script
        assert 'state="args"' in script
        # Must strip $words/$CURRENT using (@) to preserve array elements
        assert "(@)words[$current_task_idx,-1]" in script
        assert "CURRENT -= current_task_idx - 1" in script

    def test_global_value_options_have_equals(self, run_poe_main):
        """Global value-taking options should have '=' for --opt=value completion."""
        result = run_poe_main("_zsh_completion")
        script = result.stdout

        # Find the _arguments -C block (global options)
        args_start = script.index("_arguments -C")
        args_end = script.index('"*::arg:->args"', args_start)
        args_block = script[args_start:args_end]

        # --directory/-C takes a value and should have = for --directory=path
        assert "=[" in args_block, (
            f"Value-taking global options should have '=' modifier. "
            f"Block:\n{args_block}"
        )
        # Specifically check --directory spec has =
        for line in args_block.split("\n"):
            if "--directory" in line and ":directory:" in line:
                assert "=[" in line, (
                    f"--directory spec should have '=' for --directory=path: {line}"
                )

    def test_stops_parsing_global_opts_after_task(self, run_poe_main):
        """Verify parsing loop stops treating words as global options after task."""
        result = run_poe_main("_zsh_completion")
        script = result.stdout

        # Should have early continue when current_task is set
        assert 'if [[ -n "$current_task" ]]; then' in script
        # The continue should appear in the for loop before DIR_ARGS/VALUE_OPTS checks
        # Find the for loop section and verify the continue is there
        loop_start = script.index("for ((i=2;")
        loop_section = script[loop_start : script.index("done", loop_start) + 4]
        assert "continue" in loop_section


@pytest.mark.skipif(shutil.which("zsh") is None, reason="zsh not available")
def test_zsh_completion_syntax(run_poe_main):
    """Validate that the generated zsh completion script has valid syntax."""
    result = run_poe_main("_zsh_completion")
    assert result.code == 0

    # zsh -n parses without executing, exits non-zero on syntax errors
    proc = subprocess.run(
        ["zsh", "-n"],
        input=result.stdout,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, f"zsh syntax error:\n{proc.stderr}"


class TestDirectoryOption:
    """Tests for -C/--directory option passthrough in completion."""

    def test_zsh_completion_script_extracts_target_path(self, run_poe_main):
        """Verify completion script extracts -C/--directory/--root args."""
        result = run_poe_main("_zsh_completion")
        script = result.stdout

        # Should detect directory args
        assert 'DIR_ARGS=("-C" "--directory" "--root")' in script
        # Should extract target_path
        assert 'target_path="${words[i+1]}"' in script
        # Should pass target_path to builtins
        assert "_zsh_describe_tasks $target_path" in script
        assert "_describe_task_args" in script
        assert "$target_path" in script


class TestZshCompletionScriptNewFeatures:
    """Structure tests for new zsh completion script features."""

    def test_has_separator_detection(self, run_poe_main):
        """Verify script detects -- separator."""
        result = run_poe_main("_zsh_completion")
        script = result.stdout

        # Should have after_separator variable
        assert "after_separator=" in script
        # Should check for -- in words
        assert '== "--"' in script
        # Should offer files only after separator
        assert "after_separator" in script

    def test_executor_has_specific_completions(self, run_poe_main):
        """Verify --executor has specific value completions."""
        result = run_poe_main("_zsh_completion")
        script = result.stdout

        # Should have executor choices including 'auto'
        assert "auto poetry simple uv virtualenv" in script

    def test_executor_opt_takes_value_no_completions(self, run_poe_main):
        """Verify --executor-opt takes a value but offers no specific completions."""
        result = run_poe_main("_zsh_completion")
        script = result.stdout

        # -X/--executor-opt should have :opt:() - takes value but no completions
        # This ensures zsh knows it consumes a value (so task completion doesn't
        # incorrectly trigger after -X)
        lines = script.split("\n")
        executor_opt_lines = [
            line for line in lines if "executor-opt" in line and '"' in line
        ]
        # Should have :opt:() to indicate it takes a value
        assert any(":opt:()" in line for line in executor_opt_lines)
        # -e/--executor should have specific executor type completions
        executor_lines = [
            line for line in lines if "executor" in line.lower() and '"' in line
        ]
        assert any("poetry simple uv virtualenv" in line for line in executor_lines)

    def test_help_has_optional_task_value(self, run_poe_main):
        """Verify --help has optional task value completion."""
        result = run_poe_main("_zsh_completion")
        script = result.stdout

        # Should have help_task state
        assert "help_task" in script
        # Should have ::task: for optional value
        assert "::task:->help_task" in script

    def test_help_task_state_handler(self, run_poe_main):
        """Verify help_task state offers task names."""
        result = run_poe_main("_zsh_completion")
        script = result.stdout

        # Should handle help_task state with pattern matching (supports multi-state)
        assert '*" help_task "*' in script

    def test_has_cache_initialization(self, run_poe_main):
        """Verify script initializes in-memory caches for fallback."""
        result = run_poe_main("_zsh_completion")
        script = result.stdout

        # Should initialize cache arrays for in-memory fallback
        assert "_poe_mem_tasks" in script
        assert "_poe_mem_args" in script
        # Should use typeset -gA for global associative arrays
        assert "typeset -gA _poe_mem_tasks" in script
        assert "typeset -gA _poe_mem_args" in script

    def test_has_cache_policy_function(self, run_poe_main):
        """Verify script defines cache policy for zsh's cache system."""
        result = run_poe_main("_zsh_completion")
        script = result.stdout

        # Should define cache policy function
        assert "_poe_caching_policy()" in script
        # Should use zsh file age test (1 hour = mh+1)
        assert "Nmh+1" in script
        # Should set cache policy via zstyle
        assert "zstyle" in script
        assert "cache-policy" in script
        assert "_poe_caching_policy" in script

    def test_task_descriptions_use_cache(self, run_poe_main):
        """Verify task state uses cache for descriptions."""
        result = run_poe_main("_zsh_completion")
        script = result.stdout

        # Should check cache before calling poe
        assert "_poe_mem_tasks[$effective_path]" in script
        # Should use effective_path (target_path or PWD)
        assert 'effective_path="${target_path:-$PWD}"' in script

    def test_describe_task_args_use_cache(self, run_poe_main):
        """Verify args state uses cache for task args."""
        result = run_poe_main("_zsh_completion")
        script = result.stdout

        # Should check cache before calling poe
        assert "_poe_mem_args[$args_cache_key]" in script
        # Should have cache key based on effective_path and task
        assert 'args_cache_key="${effective_path}|$current_task"' in script

    def test_hybrid_caching_uses_zsh_cache_functions(self, run_poe_main):
        """Verify script uses zsh's built-in cache functions."""
        result = run_poe_main("_zsh_completion")
        script = result.stdout

        # Should use zsh's cache functions for disk caching
        assert "_cache_invalid" in script
        assert "_retrieve_cache" in script
        assert "_store_cache" in script

    def test_cache_id_includes_path_transformation(self, run_poe_main):
        """Verify cache IDs transform paths for valid filenames."""
        result = run_poe_main("_zsh_completion")
        script = result.stdout

        # Task descriptions cache ID should transform slashes from effective_path
        assert 'cache_id="poe_tasks_${effective_path//\\//_}"' in script
        # Task args cache ID should also transform slashes
        assert (
            'args_cache_id="poe_args_${current_task}_${effective_path//\\//_}"'
            in script
        )

    def test_help_task_state_uses_hybrid_caching(self, run_poe_main):
        """Verify help_task state also uses hybrid disk/memory caching."""
        result = run_poe_main("_zsh_completion")
        script = result.stdout

        # Find help_task handler section - it should have same hybrid pattern
        # Look for _poe_disk_tasks array used for disk cache
        assert "_poe_disk_tasks" in script
        # Both handlers should store to disk and memory on fresh fetch
        assert script.count("_store_cache") >= 2  # task + help_task handlers
        assert script.count("_retrieve_cache") >= 2

    def test_fresh_fetch_stores_to_both_caches(self, run_poe_main):
        """Verify fresh data is stored to both disk and in-memory caches."""
        result = run_poe_main("_zsh_completion")
        script = result.stdout

        # On fresh fetch, should store to disk cache (no-op if disabled)
        assert "_store_cache $cache_id _poe_disk_tasks" in script
        # And also to in-memory fallback
        assert '_poe_mem_tasks[$effective_path]="$result"' in script


def test_fish_completion(run_poe_main):
    """Basic fish completion test - just verify it generates output."""
    result = run_poe_main("_fish_completion")
    # some lines to stdout and none for stderr
    assert len(result.stdout.split("\n")) > 5
    assert result.stderr == ""
    assert "Error: Unrecognised task" not in result.stdout
