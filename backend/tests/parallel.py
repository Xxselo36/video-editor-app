"""The suite in several pytest processes beside each other:

    python backend/tests/parallel.py [-n 4] [--part 1/2] [files …]
                                     [-- pytest arguments]

One process takes 11 to 16 minutes for it and waits most of that time (for
threads, child processes, ffmpeg). The files share nothing: conftest.py
gives every process a database, a bucket and directories of its own. So the
files go into groups, the big ones first and by themselves, the small ones
together (a process needs some seconds to start), and as many groups run at
once as the machine has cores.

Prints a line per group as it ends, the whole output of one that failed,
and at last the sums, the slowest groups and every failed test. Exits 1
unless all of them passed; a group in which pytest finds no test counts as
failed too. --part 1/2 and --part 2/2 on two machines are the whole suite.
CI: .github/workflows/backend.yml.
"""
from __future__ import annotations

import argparse
import collections
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parent.parent
#: Files from this size on get a process of their own, the others go
#: together up to it. (Size stands for time: nothing to keep up to date.)
GROUP_BYTES = 80_000


def files() -> list[Path]:
    """Every file pytest would collect from backend/tests."""
    return sorted(TESTS.rglob("test_*.py"))


def groups(paths: list[Path], limit: int = GROUP_BYTES) -> list[list[Path]]:
    """`paths` in groups, the biggest first; each path in exactly one."""
    out: list[tuple[int, list[Path]]] = []
    for path in sorted(paths, key=lambda p: (-p.stat().st_size, str(p))):
        size = path.stat().st_size
        for i, (total, group) in enumerate(out):
            if total + size <= limit:
                out[i] = (total + size, [*group, path])
                break
        else:
            out.append((size, [path]))
    return [group for _, group in sorted(out, key=lambda g: -g[0])]


def part_of(all_groups: list[list[Path]], part: str) -> list[list[Path]]:
    """`part` "i/n" of the groups: every n-th from the i-th on, so that each
    part gets big ones and small ones."""
    i, _, n = part.partition("/")
    if not (i.isdigit() and n.isdigit() and 1 <= int(i) <= int(n)):
        raise ValueError(f"--part {part}: 1/2 and 2/2, for example")
    return all_groups[int(i) - 1::int(n)]


def counts(output: str) -> collections.Counter[str]:
    """The numbers in pytest's last line ("3 failed, 120 passed in 4.05s")."""
    lines = [ln for ln in output.splitlines() if re.search(r" in \d+\.\d+s", ln)]
    found = re.findall(r"(\d+) (passed|failed|errors?|skipped|xfailed|xpassed|deselected)", lines[-1] if lines else "")
    return collections.Counter({("error" if k == "errors" else k): int(n) for n, k in found})


def main(argv: list[str]) -> int:
    cut = argv.index("--") if "--" in argv else len(argv)
    own, extra = argv[:cut], argv[cut + 1:]
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-n", type=int, default=os.cpu_count() or 2, help="processes at once (default: the cores)")
    ap.add_argument("--part", default="1/1", help="only this part of the groups, e.g. 1/2")
    ap.add_argument("files", nargs="*", help="test files (default: all)")
    args = ap.parse_args(own)
    todo = part_of(groups([Path(f).resolve() for f in args.files] or files()), args.part)
    print(f"{sum(map(len, todo))} files in {len(todo)} groups, {args.n} at once", flush=True)

    def run(group: list[Path]) -> tuple[list[Path], int, str, float]:
        t0 = time.monotonic()
        names = [str(p.relative_to(ROOT)) for p in group]
        p = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *extra, *names],
                           cwd=ROOT, text=True, errors="replace", stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        took = time.monotonic() - t0
        # (One write per group: they end while others do.)
        head = f"{took:6.1f} s  {'ok    ' if p.returncode == 0 else 'FAILED'} {' '.join(q.name for q in group)}"
        sys.stdout.write(f"{head}: {', '.join(f'{n} {k}' for k, n in counts(p.stdout).items()) or 'no result'}\n"
                         + ("" if p.returncode == 0 else f"{p.stdout}\n{head}\n"))
        sys.stdout.flush()
        return group, p.returncode, p.stdout, took

    t0 = time.monotonic()
    with ThreadPoolExecutor(max(1, args.n)) as pool:
        done = list(pool.map(run, todo))
    total: collections.Counter[str] = collections.Counter()
    for _, _, out, _ in done:
        total += counts(out)
    print("\nslowest:")
    for group, _, _, took in sorted(done, key=lambda d: -d[3])[:8]:
        print(f"{took:6.1f} s  {' '.join(p.name for p in group)}")
    bad = [d for d in done if d[1] != 0]
    for _, code, out, _ in bad:
        print("\n".join(ln for ln in out.splitlines() if ln.startswith(("FAILED ", "ERROR "))) or f"pytest ended with {code}")
    print(f"\n{', '.join(f'{n} {k}' for k, n in total.items())} in {time.monotonic() - t0:.0f} s"
          + (f"; {len(bad)} of {len(done)} groups FAILED" if bad else ""), flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
