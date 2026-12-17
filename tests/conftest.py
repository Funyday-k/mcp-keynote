"""Shared fixtures for keynote-mcp tests."""

import subprocess
from unittest.mock import patch

import pytest

from keynote_mcp.utils.applescript_runner import AppleScriptRunner


@pytest.fixture
def mock_subprocess_run():
    """Patch subprocess.run to prevent real osascript calls."""
    with patch("keynote_mcp.utils.applescript_runner.subprocess.run") as mock_run:
        mock_run.return_value = subprocess.CompletedProcess(
            args=["osascript", "-"],
            returncode=0,
            stdout="success",
            stderr="",
        )
        yield mock_run


@pytest.fixture
def runner(mock_subprocess_run):
    """AppleScriptRunner with mocked subprocess."""
    return AppleScriptRunner()
