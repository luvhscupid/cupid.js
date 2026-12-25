"""The benchmark's throwaway project, and the scripted answers for its two tasks."""
import os
import subprocess
from pathlib import Path


def module(name, n):
    out = [f'"""{name}: shop helpers for {name} (generated for the benchmark)."""', "from __future__ import annotations",
           "", "import math", "", ""]
    for i in range(n):
        out += [f"def {name}_rule_{i}(quantity: int, unit_price: float, factor: float = {1 + i / 10}) -> float:",
                f'    """Rule {i} of {name}: total for a line, rounded to cents.', "",
                "    A negative quantity is an input error. A zero quantity costs nothing.", '    """',
                "    if quantity < 0:", f'        raise ValueError("{name} rule {i}: quantity must be 0 or more")',
                "    if quantity == 0:", "        return 0.0", "    subtotal = quantity * unit_price * factor",
                f"    adjustment = math.floor(subtotal / 100) * {i % 4}", "    return round(subtotal - adjustment, 2)",
                "", ""]
    return "\n".join(out).rstrip() + "\n"


def suite(name, n):
    out = ["import os", "import sys", "sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))",
           "import pytest", f"import {name}", "", ""]
    for i in range(n):
        out += [f"def test_{name}_rule_{i}_zero():", f"    assert {name}.{name}_rule_{i}(0, 5.0) == 0.0", "", "",
                f"def test_{name}_rule_{i}_negative():", "    with pytest.raises(ValueError):",
                f"        {name}.{name}_rule_{i}(-1, 5.0)", "", ""]
    return "\n".join(out).rstrip() + "\n"


MODS = {"pricing": 22, "stock": 18, "report": 14}
FEATURE = {  # task: (module, function, right body, (right bit, wrong bit), Work's own test, criterion)
    "T1": ("pricing", "bulk_discount", '''

def bulk_discount(quantity: int, unit_price: float, tiers: list[tuple[int, float]]) -> float:
    """Total for a line with the best tier the quantity reaches. Tiers are (minimum quantity, percent off)."""
    if quantity < 0 or unit_price < 0:
        raise ValueError("quantity and unit price must be 0 or more")
    percent = max((off for least, off in tiers if quantity >= least), default=0.0)
    return round(quantity * unit_price * (1 - percent / 100), 2)
''', ("quantity >= least", "quantity > least + 5"), '''

def test_bulk_discount_reaches_the_tier():
    assert pricing.bulk_discount(120, 1.0, [(10, 5.0), (100, 20.0)]) == 96.0
''', "C1: bulk_discount(quantity, unit_price, tiers) returns the line total with the best tier reached; "
     "reaching a tier exactly counts"),
    "T2": ("stock", "reorder_list", '''

def reorder_list(levels: dict[str, int], minimum: int) -> list[str]:
    """Names of the items below the minimum, lowest stock first, then by name."""
    low = [(count, name) for name, count in levels.items() if count < minimum]
    return [name for count, name in sorted(low)]
''', ("count < minimum", "count <= minimum - 2"), '''

def test_reorder_list_puts_the_lowest_first():
    assert stock.reorder_list({"rice": 3, "salt": 0, "oil": 9}, 5) == ["salt", "rice"]
''', "C2: reorder_list(levels, minimum) returns the names below the minimum, lowest stock first, then by name"),
}
CHECK = {
    "C1": '''import sys
sys.path.insert(0, "src")
import pytest
from pricing import bulk_discount

TIERS = [(10, 5.0), (25, 10.0), (50, 15.0), (100, 20.0)]
CASES = [(q, p, round(q * p * (1 - next((o for l, o in reversed(TIERS) if q >= l), 0) / 100), 2))
         for q in (0, 1, 9, 10, 11, 24, 25, 26, 50, 51, 55, 99, 100, 101, 104) for p in (1.0, 2.5, 19.99)]


@pytest.mark.parametrize("quantity,price,expected", CASES)
def test_bulk_discount(quantity, price, expected):
    got = bulk_discount(quantity, price, TIERS)
    assert got == expected, f"quantity {quantity} at {price}: expected {expected}, got {got}"


def test_negative_is_refused():
    with pytest.raises(ValueError):
        bulk_discount(-1, 1.0, TIERS)
''',
    "C2": '''import sys
sys.path.insert(0, "src")
import pytest
from stock import reorder_list


@pytest.mark.parametrize("minimum", range(1, 25))
def test_reorder_list(minimum):
    levels = {f"item{i:02d}": (i * 7) % 25 for i in range(25)}
    want = [n for c, n in sorted((c, n) for n, c in levels.items() if c < minimum)]
    assert reorder_list(levels, minimum) == want
''',
}

# What Work must see in the output of its first try to fix it: a wrong value next to the right one.
NEEDED = {"T1": "quantity 10 at 1.0: expected 9.5, got 10.0", "T2": "assert ['item00'"}
STEPS = '''import sys
for i in range(int(sys.argv[1])):
    print(f"[{i // 60:02d}:{i % 60:02d}] step {i}: bundled module shop/part_{i % 97}.py in {i % 13} ms", flush=False)
'''


def make(root: Path):
    (root / "src").mkdir(parents=True)
    (root / "tests").mkdir()
    for m, n in MODS.items():
        (root / "src" / f"{m}.py").write_text(module(m, n), encoding="utf-8")
        (root / "tests" / f"test_{m}.py").write_text(suite(m, n), encoding="utf-8")
    (root / "README.md").write_text("# Shop helpers\n\nPricing, stock and report rules for a small shop.\n")
    (root / ".gitignore").write_text("__pycache__/\n.pytest_cache/\n.cupid/\n.codanna/\n")
    for a in (["init", "-q", "-b", "main"], ["config", "user.name", "t"], ["config", "user.email", "t@t"],
              ["add", "-A"], ["commit", "-qm", "init"]):
        subprocess.run(["git", *a], cwd=root, check=True, env={**os.environ})
