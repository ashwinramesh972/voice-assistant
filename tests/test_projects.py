"""Tests for finding, starting and switching projects. Nothing real is started or stopped."""

import queue
import threading

import pytest

from assistant import projects as module
from assistant.actions import ActionError
from assistant.projects import Projects

AUTH = {"name": "auth", "port": 5001, "folder": "C:\\work\\auth"}
SHOP = {"name": "Shop", "action": "run", "target": "shop.bat", "services": [
    {"name": "backend", "port": 5000, "folder": "C:\\work\\shop"},
    {"name": "frontend", "port": 3000, "folder": "C:\\work\\shop\\web"}, AUTH]}
BLOG = {"name": "Blog", "action": "run", "target": "blog.bat", "services": [
    {"name": "backend", "port": 5000, "folder": "C:\\work\\blog"}, AUTH]}
STOP = {"name": "Stop", "action": "run", "target": "stop.bat", "stops_projects": True}

SHOP_BACKEND = {5000: "c:\\work\\shop\\venv\\scripts\\python.exe"}
SHOP_UP = SHOP_BACKEND | {3000: 'node "c:\\work\\shop\\web\\node_modules\\vite.js"'}
AUTH_UP = {5001: "c:\\work\\auth\\venv\\scripts\\python.exe"}


class Setup:
    """Projects on a pretend computer: `users` says which program uses which port."""

    def __init__(self, users=None, commands=(SHOP, BLOG, STOP), after_stop=None, stop_error=None, answers=True):
        self.users = dict(users or {})
        self.after_stop = {} if after_stop is None else after_stop
        self.stop_error, self.answers = stop_error, answers
        self.done: list[str] = []
        self.said: queue.Queue = queue.Queue()
        self.projects = Projects(list(commands), self.said.put, run=lambda action, target: self.done.append(target),
                                 run_and_wait=self._stop, check_every=0.001, responds=self._responds,
                                 find_port_users=lambda ports: {p: u for p, u in self.users.items() if p in ports})

    def _responds(self, port):
        return port in self.answers if isinstance(self.answers, set) else self.answers

    def _stop(self, target, timeout):
        if self.stop_error:
            raise self.stop_error
        self.done.append(target)
        self.users = self.after_stop

    def report(self) -> str:
        return self.said.get(timeout=5)


@pytest.mark.parametrize("users, summary", [
    ({}, "No project is running."),
    (SHOP_UP, "Shop is running."),
    (SHOP_BACKEND, "Only part of Shop is running: the frontend is down."),
    (AUTH_UP, "Something I don't know is using port 5001."),  # shared, so it says nothing about the project
    ({5000: "c:\\work\\shop-old\\python.exe"}, "Something I don't know is using port 5000."),
])
def test_whats_running(users, summary):
    assert Setup(users).projects.summary() == summary


def test_whats_running_without_any_project():
    assert "can't tell" in Setup(commands=[STOP]).projects.summary()


@pytest.mark.parametrize("users, command, expected", [
    ({}, SHOP, ("", False)),
    (AUTH_UP, SHOP, ("", False)),  # the launcher reuses the shared service
    (SHOP_UP, SHOP, ("Shop is already running.", False)),
    (SHOP_UP, BLOG, ("Shop is running.", True)),
    (SHOP_BACKEND, SHOP, ("Only part of Shop is running: the frontend is down.", True)),
    ({5000: ""}, BLOG, ("Another program is using port 5000.", True)),
])
def test_what_is_in_the_way(users, command, expected):
    assert Setup(users).projects.obstacle(command) == expected


def test_without_a_stop_command_nothing_can_be_stopped():
    assert Setup(SHOP_UP, commands=[SHOP, BLOG]).projects.obstacle(BLOG) == ("Shop is running.", False)


def test_ready_is_reported_when_every_service_answers():
    setup = Setup()
    setup.projects.wait_until_ready(SHOP)
    assert setup.report() == "Shop is ready."
    assert setup.projects.obstacle(BLOG) == ("", False)


def test_a_service_that_never_answers_is_named(monkeypatch):
    monkeypatch.setattr(module, "REST_SECONDS", 0.02)
    setup = Setup(answers={5000, 5001})
    setup.projects.wait_until_ready(SHOP)
    assert setup.report() == "Shop did not start completely: the frontend is not answering."


def test_no_other_project_is_opened_while_one_is_starting():
    setup = Setup(answers=False)
    setup.projects.wait_until_ready(SHOP)
    assert setup.projects.obstacle(BLOG) == ("Shop is still starting. Please wait a moment.", False)
    assert setup.projects.obstacle(SHOP) == ("Shop is still starting.", False)
    assert setup.projects.summary() == "Shop is still starting."
    setup.projects.close()


def test_switching_stops_first_then_opens_and_reports():
    setup = Setup(SHOP_UP)
    setup.projects.switch_to(BLOG)
    assert setup.report() == "Blog is ready."
    assert setup.done == ["stop.bat", "blog.bat"]


def test_nothing_is_opened_when_the_port_stays_busy():
    setup = Setup(SHOP_UP, after_stop=SHOP_UP)
    setup.projects.switch_to(BLOG)
    assert setup.report() == "I couldn't free port 5000, so I didn't open Blog."
    assert setup.done == ["stop.bat"]


def test_nothing_is_opened_when_stopping_fails():
    setup = Setup(SHOP_UP, stop_error=ActionError("File not found: stop.bat"))
    setup.projects.switch_to(BLOG)
    assert "couldn't open Blog" in setup.report()
    assert setup.done == []


@pytest.mark.parametrize("after_stop, report", [
    ({}, "Everything is stopped."),
    ({3000: SHOP_UP[3000]}, "I stopped what I could, but the frontend is still running for Shop."),
])
def test_stopping_everything_reports_the_truth(after_stop, report):
    setup = Setup(SHOP_UP, after_stop=after_stop)
    setup.projects.stop_everything()
    assert setup.report() == report


def test_stopping_everything_ends_the_wait_for_a_project():
    setup = Setup(answers=False)
    setup.projects.wait_until_ready(SHOP)
    setup.projects.stop_everything()
    assert setup.report() == "Everything is stopped."
    assert setup.projects.summary() == "No project is running."
    assert setup.said.empty()  # no late "Shop did not start"


def test_an_unexpected_error_is_reported_and_does_not_block_the_next_project():
    setup = Setup(stop_error=RuntimeError("boom"))
    setup.projects.switch_to(BLOG)
    assert setup.report() == "Something went wrong: boom"
    for thread in threading.enumerate():
        if thread.name == "assistant-projects":
            thread.join(5)
    assert setup.projects.obstacle(BLOG) == ("", False)


def test_the_search_for_the_project_folder_ends_at_the_shell():
    # The terminal window was opened for another project, which must not count.
    table = {
        1: {"ProcessId": 1, "ParentProcessId": 0, "ExecutablePath": "C:\\WindowsTerminal.exe", "CommandLine": "wt -d C:\\work\\blog"},
        2: {"ProcessId": 2, "ParentProcessId": 1, "ExecutablePath": "C:\\Windows\\cmd.exe", "CommandLine": "cmd /k"},
        3: {"ProcessId": 3, "ParentProcessId": 2, "ExecutablePath": "C:\\work\\shop\\venv\\python.exe", "CommandLine": None},
        4: {"ProcessId": 4, "ParentProcessId": 3, "ExecutablePath": "C:\\Python\\python.exe", "CommandLine": "python app.py"},
    }
    text = module._describe(4, table)
    assert "c:\\work\\shop\\" in text and "blog" not in text


def test_listening_ports_are_read_from_netstat(monkeypatch):
    output = ("  Proto  Lokale Adresse   Remoteadresse   Status        PID\n"
              "  TCP    127.0.0.1:5000   0.0.0.0:0       ABHÖREN       11\n"
              "  TCP    [::1]:5173       [::]:0          ABHÖREN       12\n"
              "  TCP    127.0.0.1:9999   127.0.0.1:5000  HERGESTELLT   13\n"
              "  UDP    0.0.0.0:123      *:*                           14\n")
    monkeypatch.setattr(module, "_run_hidden", lambda command: output)
    assert module._listening_pids() == {5000: 11, 5173: 12}
