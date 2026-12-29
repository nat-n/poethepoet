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
