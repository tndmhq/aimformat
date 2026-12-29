"""Plant thirty conditional faults in copied operation modules and run their tests."""

import ast
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
out = Path(tempfile.gettempdir()) / "aimformat-mutation-v06"
out.mkdir(parents=True, exist_ok=True)
os.chdir(root)
source = root / "src" / "aimformat"
with (out / "baseline.txt").open("w") as baseline_log:
    baseline = subprocess.run(
        [sys.executable, "-m", "pytest", "tests/test_v06_operations.py", "-q", "-o", "addopts="],
        env={**os.environ, "PYTHONPATH": str(root / "src")},
        stdout=baseline_log,
        stderr=subprocess.STDOUT,
    )
if baseline.returncode:
    raise SystemExit("unmodified operation tests failed; no mutation result can be counted")
print("Unmodified operation tests passed", flush=True)

catalog = json.loads((root / "tests/fixtures/v06/operation-faults.json").read_text())
mutants = []
for fault in catalog:
    module = fault["module"]
    tree = ast.parse((source / "v06" / f"{module}.py").read_text())
    matches = [
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.Compare) and ast.unparse(n) == fault["expression"]
    ]
    node = matches[fault["occurrence"]]
    mutants.append((module, node.lineno, node.col_offset))
assert len(mutants) == 30
results = []
for number, (module, line, column) in enumerate(mutants, 1):
    work = out / f"fault-{number}"
    package = work / "aimformat"
    shutil.copytree(source, package, ignore=shutil.ignore_patterns("__pycache__"))
    path = package / "v06" / f"{module}.py"
    tree = ast.parse(path.read_text())
    swaps = {
        ast.Eq: ast.NotEq,
        ast.NotEq: ast.Eq,
        ast.Lt: ast.GtE,
        ast.LtE: ast.Gt,
        ast.Gt: ast.LtE,
        ast.GtE: ast.Lt,
        ast.In: ast.NotIn,
        ast.NotIn: ast.In,
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare) and (node.lineno, node.col_offset) == (line, column):
            old = type(node.ops[0]).__name__
            node.ops[0] = swaps[type(node.ops[0])]()
            new = type(node.ops[0]).__name__
            break
    path.write_text(ast.unparse(tree) + "\n")
    with (out / f"fault-{number}.txt").open("w") as log:
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "tests/test_v06_operations.py",
                "-xq",
                "-o",
                "addopts=",
                "--basetemp",
                str(work / "tmp"),
            ],
            env={**os.environ, "PYTHONPATH": str(work)},
            stdout=log,
            stderr=subprocess.STDOUT,
        )
    results.append(
        dict(
            fault=number,
            module=module,
            line=line,
            old=old,
            new=new,
            caught=result.returncode == 1
            and "FAILED tests/" in (out / f"fault-{number}.txt").read_text(),
            exit=result.returncode,
        )
    )
    print(json.dumps(results[-1]), flush=True)
    shutil.rmtree(work)
(out / "results.json").write_text(json.dumps(results, indent=2) + "\n")
print(f"{sum(r['caught'] for r in results)}/30 faults caught", flush=True)
