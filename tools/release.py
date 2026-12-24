#!/usr/bin/env python3
"""Build the public Cupid.js plugin from src/ (decision D7: the public build has no evo code).

Usage: python3 tools/release.py [out_dir]   (default: public/js, which the marketplace serves)
Removes skills/evo/, lib/cupid_evo.py and every evo block in cupid_cli.py. The SessionEnd hook stays:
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
    launcher = out / "bin" / "cupid"  # same markers, at the start of a line in the bash launcher
    lt = launcher.read_text(encoding="utf-8")
    ls_, le = lt.index("# evo:begin"), lt.index("# evo:end\n") + len("# evo:end\n")
    launcher.write_text(lt[:ls_] + lt[le:], encoding="utf-8", newline="\n")
    cli = out / "lib" / "cupid_cli.py"
    text = cli.read_text(encoding="utf-8")
    blocks = re.compile(r"^[ \t]*# evo:begin\b.*?^[ \t]*# evo:end[^\n]*\n", re.M | re.S)  # every block, whole lines
    if not blocks.search(text):
        sys.exit("release: no evo block found in cupid_cli.py")
    text = blocks.sub("", text)
    if "evo:begin" in text or "evo:end" in text:
        sys.exit("release: an evo marker is left in cupid_cli.py")
    cli.write_text(text, encoding="utf-8", newline="\n")
    plugin_file = out / ".claude-plugin" / "plugin.json"
    plugin = json.loads(plugin_file.read_text(encoding="utf-8"))
    plugin["description"] = plugin["description"].replace(", /js:evo", "")
    plugin_file.write_text(json.dumps(plugin, indent=2) + "\n", encoding="utf-8", newline="\n")
    shutil.copyfile(ROOT / "LICENSE", out / "LICENSE")
    (out / "README.md").write_text(
        "# Cupid.js\n\nPlug Cupid.js into your agent, and it runs the whole team for you. A Claude Code plugin "
        "(\"js\" means just): you keep talking to the agent you trust, which steps into the Lead role; behind it a "
        "Brain plans, Work builds and Test proves the result with evidence tied to the exact code state. Every step is "
        "checked by a helper, so whatever model fills a role, it gets caught when it's wrong.\n\n"
        "Modes: /js:think (plan), /js:exec (build and verify), /js:read (review with evidence), "
        "/js:install (add a skill through quarantine and an adapter), /js:doctor (health check and settings). "
        "Run /js:doctor once in a project first.\n\n"
        "Needs Python 3.9+ for the cupid helper, git, and on Windows Git Bash. Codanna and context-mode are checked "
        "before every run.\n\n"
        "Cost: one tiny task, run once per setup on a real install: $0.11 with every role on Haiku, $0.28 with "
        "Brain on Sonnet, $0.71 on 0.4.4 with Lead and Brain on Sonnet. Your own agent is Lead; "
        "pick the roles' models in /js:doctor or leave them on auto, and a model you set is always used.\n\n"
        "ficent code: the helper checks that Work's code is lean and tested: a test that fails before the change "
        "when the project has tests, no name nothing references, no undeclared dependency, a short report, and a "
        "diff budget per task size that's flagged to you.\n\n"
        "The local-model option is a stub for now: its jobs fall back to Haiku.\n\n"
        "Details: https://github.com/luvhscupid/cupid.js\n\nLicense: MIT (see LICENSE).\n",
        encoding="utf-8", newline="\n")
    # every text file, the launcher (no suffix) included
    leftovers = [str(p) for p in out.rglob("*") if p.is_file() and (p.suffix in (".py", ".json", ".md", ".sh", "")
                 or p.parent.name == "bin") and re.search(r"\bevo\b", p.read_text(encoding="utf-8", errors="ignore"), re.I)]
    if leftovers:
        sys.exit(f"release: evo code still present in {leftovers}")
    return out


if __name__ == "__main__":
    dest = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "public" / "js"
    print(build(dest.resolve()))
