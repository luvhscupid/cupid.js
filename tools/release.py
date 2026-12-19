#!/usr/bin/env python3
"""Build the public Cupid.js plugin from src/ (decision D7: the public build has no evo code).

Usage: python3 tools/release.py [out_dir]   (default: dist/js)
Removes skills/evo/, lib/cupid_evo.py and the SessionEnd hook that writes evo records.
"""
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVO_PATHS = ["skills/evo", "lib/cupid_evo.py"]


def build(out: Path) -> Path:
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(ROOT / "src", out, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    for rel in EVO_PATHS:
        p = out / rel
        if p.is_dir():
            shutil.rmtree(p)
        elif p.exists():
            p.unlink()
    cli = out / "lib" / "cupid_cli.py"
    text = cli.read_text(encoding="utf-8")
    start, end = text.index("    # evo:begin"), text.index("    # evo:end\n") + len("    # evo:end\n")
    cli.write_text(text[:start] + text[end:], encoding="utf-8")
    hooks_file = out / "hooks" / "hooks.json"
    hooks = json.loads(hooks_file.read_text(encoding="utf-8"))
    hooks["hooks"].pop("SessionEnd", None)
    hooks_file.write_text(json.dumps(hooks, indent=2) + "\n", encoding="utf-8")
    plugin_file = out / ".claude-plugin" / "plugin.json"
    plugin = json.loads(plugin_file.read_text(encoding="utf-8"))
    plugin["description"] = plugin["description"].replace(", /js:evo", "")
    plugin_file.write_text(json.dumps(plugin, indent=2) + "\n", encoding="utf-8")
    (out / "README.md").write_text(
        "# Cupid.js\n\nA Claude Code plugin (\"js\" means just). You talk to one Lead; behind it a Brain plans, "
        "Work builds and Test proves the result with evidence tied to the exact code state.\n\n"
        "Modes: /js:think (plan), /js:exec (build and verify), /js:read (review with evidence), "
        "/js:install (add a skill through quarantine and an adapter).\n\n"
        "Needs Python 3.9+ for the cupid helper. Codanna and Headroom are checked before every run.\n",
        encoding="utf-8")
    leftovers = [str(p) for p in out.rglob("*") if p.is_file() and p.suffix in (".py", ".json", ".md")
                 and re.search(r"\bevo\b", p.read_text(encoding="utf-8", errors="ignore"), re.I)]
    if leftovers:
        sys.exit(f"release: evo code still present in {leftovers}")
    return out


if __name__ == "__main__":
    dest = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "dist" / "js"
    print(build(dest.resolve()))
