"""Runs the tests in parallel: most by file, the slower interface tests one by one."""

import os
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SLOW = ("test_ui", "test_controls")
ROOT = Path(__file__).parent.parent


def names() -> list[str]:
    files = sorted(path.stem for path in (ROOT / "tests").glob("test_*.py"))
    groups = [f"tests.{name}" for name in files if name not in SLOW]
    sys.path.insert(0, str(ROOT))
    load = unittest.defaultTestLoader.loadTestsFromName
    modules = [load(f"tests.{name}") for name in SLOW]
    return groups + [t.id() for module in modules for tests in module for t in tests]


def run(name: str) -> tuple[str, subprocess.CompletedProcess]:
    command = [sys.executable, "-B", "-m", "unittest", name]
    return name, subprocess.run(command, cwd=ROOT, capture_output=True, text=True)


def main() -> None:
    failed = False
    with ThreadPoolExecutor(min(6, os.cpu_count() or 2)) as pool:
        for name, result in pool.map(run, names()):
            summary = result.stderr.strip().splitlines()[-1]
            print(f"{'ok  ' if result.returncode == 0 else 'FAIL'}  {name}  {summary}")
            if result.returncode:
                failed = True
                print(result.stderr)
    sys.exit(failed)


if __name__ == "__main__":
    main()
