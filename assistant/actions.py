"""Opens a command's target: runs a script, starts an app, or opens a URL."""

import os
import subprocess
import webbrowser


class ActionError(Exception):
    """Raised when a command's target cannot be opened."""


def run_action(action: str, target: str) -> None:
    """Open the target the way its action type says.

    - "run": a script such as a .bat file
    - "app": an installed program or Store app
    - "url": a website, opened in the default browser
    """
    if action == "url":
        webbrowser.open(target)
        return

    if action in ("run", "app"):
        path = os.path.expandvars(target)

        # Only scripts are checked on disk: Store apps are opened by app ID
        # (shell:AppsFolder\...), which is not a real file path.
        if action == "run" and not os.path.isfile(path):
            raise ActionError(f"File not found: {path}")

        try:
            # Same as a double-click: Windows picks the right program for the file.
            os.startfile(path)
        except OSError as exc:
            raise ActionError(f"Could not open {path}: {exc}") from exc
        return

    raise ActionError(f"Unknown action type: {action}")


def run_and_wait(target: str, timeout: float) -> None:
    """Run a script in its own console window and wait until it has finished."""
    path = os.path.expandvars(target)
    if not os.path.isfile(path):
        raise ActionError(f"File not found: {path}")
    try:
        subprocess.run([path], timeout=timeout, creationflags=subprocess.CREATE_NEW_CONSOLE)
    except subprocess.TimeoutExpired as exc:
        raise ActionError(f"{os.path.basename(path)} did not finish within {timeout:.0f} seconds") from exc
    except OSError as exc:
        raise ActionError(f"Could not run {path}: {exc}") from exc
