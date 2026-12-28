"""Projects are commands with "services": programs that listen on a port once they run.

This module finds out which projects are running, waits until one is ready, and stops
everything first when another project is in the way.
"""

import http.client
import json
import os
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from assistant.actions import ActionError, run_action, run_and_wait

START_SECONDS = 300  # Docker and the database may have to start first
REST_SECONDS = 90    # once one service answers, the others should follow soon
STOP_SECONDS = 120
CHECK_EVERY = 2.0
# A shell only started the program. What is above it (a terminal window, an editor)
# may belong to another project, so the search for the project folder ends there.
SHELLS = ("cmd.exe", "powershell.exe", "pwsh.exe", "bash.exe")


def _run_hidden(command: list[str]) -> str:
    """Run a Windows tool without a flashing console window; "" if it fails."""
    try:
        return subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=20, creationflags=subprocess.CREATE_NO_WINDOW).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _listening_pids() -> dict[int, int]:
    """Every port something is listening on, with the id of that process."""
    pids = {}
    for line in _run_hidden(["netstat", "-ano"]).splitlines():
        parts = line.split()
        # The state column is translated on some systems, but only a listening
        # socket has no port on the other side (":0").
        if len(parts) == 5 and parts[0] == "TCP" and parts[2].endswith(":0"):
            pids[int(parts[1].rpartition(":")[2])] = int(parts[4])
    return pids


def _process_table() -> dict[int, dict]:
    output = _run_hidden([
        "powershell", "-NoProfile", "-Command",
        "[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
        "Get-CimInstance Win32_Process -Property ProcessId,ParentProcessId,ExecutablePath,CommandLine | "
        "Select-Object ProcessId,ParentProcessId,ExecutablePath,CommandLine | ConvertTo-Json -Compress"])
    try:
        return {process["ProcessId"]: process for process in json.loads(output)}
    except ValueError:
        return {}


def _describe(pid: int, table: dict[int, dict]) -> str:
    """The paths and command lines of a process and its parents, up to the first shell.

    The program itself is often a shared one ("python.exe"), while the project's own
    path only shows up in its arguments or in the process that started it.
    """
    lines, seen = [], set()
    while pid in table and pid not in seen:
        seen.add(pid)
        path = table[pid]["ExecutablePath"] or ""
        if path.lower().endswith(SHELLS):
            break
        lines += [path, table[pid]["CommandLine"] or ""]
        pid = table[pid]["ParentProcessId"]
    return "\n".join(lines).replace("/", "\\").lower()


def find_port_users(ports: set[int]) -> dict[int, str]:
    """For each of these ports that is in use: a description of the program using it."""
    pids = {port: pid for port, pid in _listening_pids().items() if port in ports}
    if not pids:
        return {}  # the usual case; reading the process table takes about a second
    table = _process_table()
    return {port: _describe(pid, table) for port, pid in pids.items()}


def responds(port: int) -> bool:
    """True if a web server answers on this port, whatever its answer is."""
    connection = http.client.HTTPConnection("localhost", port, timeout=5)
    try:
        connection.request("GET", "/")
        connection.getresponse()
        return True
    except (OSError, http.client.HTTPException):
        return False
    finally:
        connection.close()


def _join(names: list[str]) -> str:
    """["a", "b", "c"] -> "a, b and c"."""
    return " and ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)


def _is_or_are(names: list[str]) -> str:
    return f"the {_join(names)} {'is' if len(names) == 1 else 'are'}"


@dataclass
class State:
    """Which services of one project are up."""

    name: str
    up: list[str] = field(default_factory=list)
    down: list[str] = field(default_factory=list)


class Projects:
    """Starts and stops projects on a background thread, one at a time.

    report is called from that thread with a sentence for the user.
    """

    def __init__(self, commands: list[dict], report: Callable[[str], None] = lambda text: None,
                 run=run_action, run_and_wait=run_and_wait, find_port_users=find_port_users,
                 responds=responds, check_every: float = CHECK_EVERY):
        self.report = report
        self._run, self._run_and_wait = run, run_and_wait
        self._find_port_users, self._responds = find_port_users, responds
        self._check_every = check_every
        self._projects = [command for command in commands if command.get("services")]
        self._stop_command = next((command for command in commands if command.get("stops_projects")), None)
        self._starting = ""               # name of the project that is being started
        self._cancel = threading.Event()  # ends the current wait; every task gets a new one

    def _own_services(self, command: dict) -> list[dict]:
        """The services no other project uses. A shared one says nothing about which project runs."""
        others = {service["folder"].lower() for other in self._projects if other is not command
                  for service in other["services"]}
        return [service for service in command["services"] if service["folder"].lower() not in others]

    def _states(self, users: dict[int, str]) -> list[State]:
        """The projects that are running, completely or partly."""
        states = []
        for command in self._projects:
            state = State(command["name"])
            for service in self._own_services(command):
                folder = os.path.expandvars(service["folder"]).replace("/", "\\").rstrip("\\").lower() + "\\"
                is_up = folder in users.get(service["port"], "")
                (state.up if is_up else state.down).append(service["name"])
            if state.up:
                states.append(state)
        return states

    def _all_ports(self) -> set[int]:
        return {service["port"] for command in self._projects for service in command["services"]}

    # --- Questions ---

    def summary(self) -> str:
        """Say what is running."""
        if not self._projects:
            return "I can't tell. No command has \"services\" in the commands file."
        users = self._find_port_users(self._all_ports())
        states = self._states(users)
        lines = [f"{self._starting} is still starting."] if self._starting else []
        for state in states:
            if state.name == self._starting:
                continue
            if state.down:
                lines.append(f"Only part of {state.name} is running: {_is_or_are(state.down)} down.")
            else:
                lines.append(f"{state.name} is running.")
        if not lines:
            ports = _join([str(port) for port in sorted(users)])
            return f"Something I don't know is using port {ports}." if users else "No project is running."
        return " ".join(lines)

    def obstacle(self, command: dict) -> tuple[str, bool]:
        """Why this project cannot simply be opened, and whether stopping everything helps.

        ("", False) means nothing is in the way.
        """
        name = command["name"]
        if self._starting:
            is_same = self._starting == name
            return f"{self._starting} is still starting." + ("" if is_same else " Please wait a moment."), False

        users = self._find_port_users(self._all_ports())
        states = {state.name: state for state in self._states(users)}
        if name in states and not states[name].down:
            return f"{name} is already running.", False

        taken = [service["port"] for service in self._own_services(command) if service["port"] in users]
        if not taken:
            return "", False
        if name in states:
            reason = f"Only part of {name} is running: {_is_or_are(states[name].down)} down."
        elif states:
            reason = f"{_join(list(states))} {'is' if len(states) == 1 else 'are'} running."
        else:
            reason = f"Another program is using port {_join([str(port) for port in taken])}."
        return reason, self._stop_command is not None

    # --- Tasks. They return at once and report the result later. ---

    def wait_until_ready(self, command: dict) -> None:
        """Report when every service of a project that was just opened answers."""
        self._begin(command["name"], lambda cancel: self._wait_until_ready(command, cancel))

    def switch_to(self, command: dict) -> None:
        """Stop everything, then open this project."""
        self._begin(command["name"], lambda cancel: self._switch(command, cancel))

    def stop_everything(self) -> None:
        self._begin("", self._stop_and_report)

    def close(self) -> None:
        self._cancel.set()

    def _begin(self, starting: str, task: Callable[[threading.Event], None]) -> None:
        self._cancel.set()
        self._cancel = cancel = threading.Event()
        self._starting = starting

        def work():
            try:
                task(cancel)
            except Exception as exc:
                self.report(f"Something went wrong: {exc}")
            finally:
                if self._cancel is cancel:  # otherwise a newer task has taken over
                    self._starting = ""

        threading.Thread(target=work, name="assistant-projects", daemon=True).start()

    def _finish(self, cancel: threading.Event, text: str) -> None:
        """Report the end of a task, unless it was replaced by a newer one."""
        if not cancel.is_set():
            self._starting = ""
            self.report(text)

    def _stop(self) -> None:
        self._run_and_wait(self._stop_command["target"], STOP_SECONDS)

    def _stop_and_report(self, cancel: threading.Event) -> None:
        try:
            self._stop()
        except ActionError as exc:
            self._finish(cancel, f"Sorry, stopping didn't work. ({exc})")
            return
        left = self._states(self._find_port_users(self._all_ports()))
        if left:
            parts = [f"{_is_or_are(state.up)} still running for {state.name}" for state in left]
            self._finish(cancel, f"I stopped what I could, but {_join(parts)}.")
        else:
            self._finish(cancel, "Everything is stopped.")

    def _switch(self, command: dict, cancel: threading.Event) -> None:
        name = command["name"]
        try:
            self._stop()
            ports = {service["port"] for service in self._own_services(command)}
            taken = sorted(self._find_port_users(ports))
            if taken:
                ports_text = _join([str(port) for port in taken])
                self._finish(cancel, f"I couldn't free port {ports_text}, so I didn't open {name}.")
                return
            if cancel.is_set():
                return
            self._run(command["action"], command["target"])
        except ActionError as exc:
            self._finish(cancel, f"Sorry, I couldn't open {name}. ({exc})")
            return
        self._wait_until_ready(command, cancel)

    def _wait_until_ready(self, command: dict, cancel: threading.Event) -> None:
        own = {service["name"] for service in self._own_services(command)}
        waiting = {service["name"]: service["port"] for service in command["services"]}
        deadline = time.monotonic() + START_SECONDS
        while not cancel.wait(self._check_every):
            up = [service for service, port in waiting.items() if self._responds(port)]
            for service in up:
                del waiting[service]
            if not waiting:
                self._finish(cancel, f"{command['name']} is ready.")
                return
            if own.intersection(up):
                deadline = min(deadline, time.monotonic() + REST_SECONDS)
            if time.monotonic() > deadline:
                verb = "is" if len(waiting) == 1 else "are"
                self._finish(cancel, f"{command['name']} did not start completely: "
                                     f"the {_join(list(waiting))} {verb} not answering.")
                return
