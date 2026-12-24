"""Codanna and context-mode: finding them, installing them on the user's yes, handing them to the roles."""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from store import WINDOWS, claude_home, read_json, settings

WHAT = {"codanna": "a map of the code, so the roles read less", "context-mode": "keeps long output out of their memory"}


def _plugin(name: str) -> Path | None:
    installed = (read_json(claude_home() / "plugins" / "installed_plugins.json", {}) or {}).get("plugins") or {}
    for key, entries in installed.items():
        if key.split("@")[0] == name:
            for e in entries if isinstance(entries, list) else [entries]:
                if isinstance(e, dict) and e.get("installPath") and Path(e["installPath"]).is_dir():
                    return Path(e["installPath"])
    return None


def found(name: str) -> list[str] | None:
    """The command that starts this tool's server, or None when it isn't here."""
    if name == "codanna":
        path = shutil.which("codanna")
        return [path, "serve", "--watch"] if path else None
    folder = _plugin("context-mode")
    if folder and (folder / "start.mjs").is_file() and shutil.which("node"):
        return [shutil.which("node"), str(folder / "start.mjs")]
    path = shutil.which("context-mode")
    return [path] if path else None


def command(name: str) -> str | None:
    """How to install it here, from its maker. None: only the user can (Codanna on Windows)."""
    if name == "context-mode":
        return "claude plugin marketplace add mksglu/context-mode && claude plugin install context-mode@context-mode"
    if shutil.which("brew"):
        return "brew install codanna"
    return None if WINDOWS else "curl -fsSL --proto '=https' --tlsv1.2 https://install.codanna.sh | sh"


def wanted(root: Path, has_code: bool) -> list[str]:
    """Both, except Codanna in a project with no code to map yet, and what the user said they don't want (`cupid set without`)."""
    refused = str(settings(root).get("without") or "")
    return [t for t in WHAT if t not in refused and (has_code or t != "codanna")]


def install(name: str) -> bool:
    cmd = command(name)
    if cmd:
        try:
            subprocess.run(cmd, shell=True, capture_output=True, timeout=600)
        except subprocess.TimeoutExpired:
            pass
        os.environ["PATH"] += os.pathsep + str(Path.home() / ".local" / "bin")
    return found(name) is not None


def servers(root: Path, has_code: bool) -> dict:
    """What a role gets. Codanna only with this project's own index: without one it would read a parent folder's."""
    out = {}
    for name in wanted(root, has_code):
        cmd = found(name)
        if cmd and (name != "codanna" or index(root, cmd[0])):
            out[name] = {"command": cmd[0], "args": cmd[1:], **({"cwd": str(root)} if name == "codanna" else {})}
    return {"mcpServers": out}


def index(root: Path, codanna: str) -> bool:
    if (root / ".codanna").is_dir():
        return True
    for args in (["init"], ["index", "."]):
        try:
            if subprocess.run([codanna, *args], cwd=root, capture_output=True, timeout=300).returncode:
                return False
        except (OSError, subprocess.TimeoutExpired):
            return False
    return (root / ".codanna").is_dir()
