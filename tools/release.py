#!/usr/bin/env python3
"""Build the public Cupid.js plugin from src/ (decision D7: the public build has no evo code).

Usage: python3 tools/release.py [out_dir]   (default: public/js, which the marketplace serves)
Removes skills/evo/, lib/cupid_evo.py and the evo block in cupid_cli.py. The SessionEnd hook stays:
in the public build it only records Lead's token use.
"""
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVO_PATHS = ["skills/evo", "lib/cupid_evo.py"]


def safe_destination(out: Path) -> None:
    """The build deletes its destination first, so refuse anything that could be real work: the repo, src/,
    any folder holding the repo, a symlink, or an existing folder that isn't an earlier build."""
    if out.is_symlink():
        sys.exit(f"release: refusing a symlink as the destination: {out}")
    out = out.resolve()
    if out == ROOT or out in ROOT.parents or out == ROOT / "src" or ROOT / "src" in out.parents:
        sys.exit(f"release: refusing to delete {out}")
    if ROOT in out.parents and ROOT / "public" not in out.parents:
        sys.exit(f"release: inside the repo, builds go under public/ only: {out}")
    if out.exists() and any(out.iterdir()):
        looks_built = (out / ".claude-plugin" / "plugin.json").is_file() and (out / "lib" / "cupid_cli.py").is_file()
        if not looks_built:
            sys.exit(f"release: {out} exists and isn't an earlier build, so it won't be deleted")


def build(out: Path) -> Path:
    safe_destination(out)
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
    plugin_file = out / ".claude-plugin" / "plugin.json"
    plugin = json.loads(plugin_file.read_text(encoding="utf-8"))
    plugin["description"] = plugin["description"].replace(", /js:evo", "")
    plugin_file.write_text(json.dumps(plugin, indent=2) + "\n", encoding="utf-8")
    (out / "README.md").write_text(
        "# Cupid.js\n\nA Claude Code plugin (\"js\" means just) built so cheap models do the work properly. You talk "
        "to one Lead; behind it a Brain plans, Work builds and Test proves the result with evidence tied to the exact "
        "code state. Every step is checked by a helper, so a cheaper model can fill a role and still get caught when "
        "it's wrong.\n\n"
        "Modes: /js:think (plan), /js:exec (build and verify), /js:read (review with evidence), "
        "/js:install (add a skill through quarantine and an adapter), /js:doctor (health check and settings). "
        "Run /js:doctor once in a project first.\n\n"
        "Needs Python 3.9+ for the cupid helper, git, and on Windows Git Bash. Codanna and context-mode are checked "
        "before every run.\n\n"
        "Cost: one small fix on a test project cost about $0.71 with Lead on Sonnet and about $0.44 with Lead on Haiku. "
        "Lead is the session's own model (`claude --model haiku` or `/model`) and most of the cost; set the other "
        "roles' models in /js:doctor.\n\n"
        "The local-model option is a stub for now: its jobs fall back to Haiku.\n\n"
        "Details: https://github.com/luvhscupid/cupid.js\n",
        encoding="utf-8")
    leftovers = [str(p) for p in out.rglob("*") if p.is_file() and p.suffix in (".py", ".json", ".md")
                 and re.search(r"\bevo\b", p.read_text(encoding="utf-8", errors="ignore"), re.I)]
    if leftovers:
        sys.exit(f"release: evo code still present in {leftovers}")
    return out


if __name__ == "__main__":
    dest = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "public" / "js"
    print(build(dest.resolve()))
