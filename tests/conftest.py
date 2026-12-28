"""Shared fixtures. No test may ever launch a real script, app or website."""

import os
import subprocess
import webbrowser

import pytest

from assistant import buttons


@pytest.fixture(autouse=True)
def opened(monkeypatch) -> list[str]:
    """Replace the real launchers with a list that records what would be opened."""
    targets: list[str] = []
    monkeypatch.setattr(os, "startfile", targets.append, raising=False)
    monkeypatch.setattr(webbrowser, "open", targets.append)
    monkeypatch.setattr(subprocess, "run", lambda command, **_: targets.append(command[0]))
    monkeypatch.setattr(buttons, "_find", lambda *_: pytest.fail("a test looked for a real button"))
    return targets


@pytest.fixture
def commands() -> list[dict]:
    """A small command list with two easily confused projects and one stop command."""
    return [
        {"name": "My App", "phrases": ["open my app", "start my app", "launch my app"],
         "action": "url", "target": "my-app"},
        {"name": "Sales CRM", "phrases": ["open sales crm", "start sales crm"],
         "action": "url", "target": "sales-crm"},
        {"name": "Support CRM", "phrases": ["open support crm", "start support crm"],
         "action": "url", "target": "support-crm"},
        {"name": "Stop everything", "phrases": ["stop everything", "stop all projects", "close everything"],
         "action": "url", "target": "stop-all", "confirm": True},
    ]
