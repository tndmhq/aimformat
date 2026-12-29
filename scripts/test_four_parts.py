"""Run each collected Python test once, across four concurrent processes."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import pytest


class Part:
    def __init__(self, number: int):
        self.number = number

    def pytest_collection_modifyitems(self, items: list) -> None:
        items[:] = items[self.number :: 4]


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    os.chdir(root)
    out = Path(tempfile.gettempdir()) / "aimformat-four-parts"
    out.mkdir(parents=True, exist_ok=True)
    temporary = out / "temporary"
    temporary.mkdir(exist_ok=True)
    os.environ["TMPDIR"] = str(temporary)
    tempfile.tempdir = str(temporary)
    sys.path.insert(0, str(root / "src"))
    children, number = [], 0
    for index in range(1, 4):
        pid = os.fork()
        if pid == 0:
            number = index
            break
        children.append(pid)
    with (out / f"part-{number}.txt").open("w") as log:
        os.dup2(log.fileno(), 1)
        os.dup2(log.fileno(), 2)
        result = int(
            pytest.main(
                ["tests", "-q", "-s", "-o", "addopts=", "--basetemp", str(out / f"tmp-{number}")],
                plugins=[Part(number)],
            )
        )
        print(f"SHARD_EXIT={result}", flush=True)
    if number:
        os._exit(result)
    for pid in children:
        _, status = os.waitpid(pid, 0)
        result |= os.waitstatus_to_exitcode(status)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
