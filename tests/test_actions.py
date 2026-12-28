"""Tests for opening targets (the real launchers are replaced in conftest.py)."""

import os
import subprocess

import pytest

from assistant.actions import ActionError, run_action, run_and_wait

REAL_RUN = subprocess.run  # conftest.py replaces it in every test


def test_url_opens_in_the_browser(opened):
    run_action("url", "https://example.com")
    assert opened == ["https://example.com"]


def test_script_path_expands_variables(opened, tmp_path, monkeypatch):
    script = tmp_path / "my-app.bat"
    script.write_text("@echo off")
    monkeypatch.setenv("MY_FOLDER", str(tmp_path))
    run_action("run", r"%MY_FOLDER%\my-app.bat")
    assert opened == [str(script)]


def test_missing_script_is_reported(opened, tmp_path):
    with pytest.raises(ActionError, match="File not found"):
        run_action("run", str(tmp_path / "missing.bat"))
    assert opened == []


def test_store_app_is_not_checked_on_disk(opened):
    run_action("app", r"shell:AppsFolder\Some!App")
    assert opened == [r"shell:AppsFolder\Some!App"]


def test_windows_error_becomes_action_error(monkeypatch):
    def fail(path):
        raise OSError("no program for this file")

    monkeypatch.setattr(os, "startfile", fail, raising=False)
    with pytest.raises(ActionError, match="no program"):
        run_action("app", "something.exe")


def test_unknown_action_is_reported():
    with pytest.raises(ActionError, match="Unknown action type"):
        run_action("fly", "x")


def test_run_and_wait_waits_for_the_script(tmp_path, monkeypatch):
    monkeypatch.setattr(subprocess, "run", REAL_RUN)
    script = tmp_path / "my script.bat"
    script.write_text("@echo off\r\necho done> \"%~dp0done.txt\"\r\n")
    run_and_wait(str(script), timeout=20)
    assert (tmp_path / "done.txt").exists()


def test_run_and_wait_reports_a_missing_or_endless_script(tmp_path, monkeypatch):
    with pytest.raises(ActionError, match="File not found"):
        run_and_wait(str(tmp_path / "nope.bat"), timeout=1)

    def never_ends(command, timeout, **_):
        raise subprocess.TimeoutExpired(command, timeout)

    script = tmp_path / "slow.bat"
    script.write_text("")
    monkeypatch.setattr(subprocess, "run", never_ends)
    with pytest.raises(ActionError, match="slow.bat did not finish within 5 seconds"):
        run_and_wait(str(script), timeout=5)
