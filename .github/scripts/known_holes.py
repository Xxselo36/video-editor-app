"""Has a package that we ship a known security hole that we haven't looked at?

Asks for
  - every package in backend/requirements.lock and requirements-gpu.lock:
    the server and the Modal images (the OSV database, osv.dev), and
  - the production packages of web/ and backend/captions/ (npm audit; high
    and critical only).
What we have looked at, and why it doesn't concern us, stands in
.github/known-holes.toml. Exit 1 when there is something else, or when one
of the two can't be asked. An entry that no longer meets anything is named,
so that it can go.

Once a week by .github/workflows/package-watch.yml, which needs no keys. By
hand, from anywhere: python .github/scripts/known_holes.py (Python 3.11+
and npm). What to do about a hit: OPERATIONS.md, "Known hole in a package".

Logs are public: package names, versions and the ids of the advisories,
nothing of their texts.
"""
from __future__ import annotations

import datetime
import json
import re
import subprocess
import sys
import time
import tomllib
import urllib.request
from pathlib import Path
from typing import Callable, NamedTuple, TypeVar

ROOT = Path(__file__).resolve().parents[2]
LOCKS = ("backend/requirements.lock", "backend/requirements-gpu.lock")
NPM = ("web", "backend/captions")
LOOKED_AT = ".github/known-holes.toml"
#: The code that ships, for an entry's `unused`.
CODE = ("backend", "src", "plugins", "web/src", "web/next.config.ts",
        ":!backend/tests")
OSV = "https://api.osv.dev/v1"
RETRY_WAIT_S = 20

T = TypeVar("T")


class Hole(NamedTuple):
    package: str                 # "brotli 1.2.0", "web: next"
    ids: tuple[str, ...]         # the advisory and its other names (CVE, …)


def _twice(ask: Callable[[], T]) -> T:
    """A network hiccup is not worth a mail."""
    try:
        return ask()
    except Exception as e:
        print(f"({type(e).__name__}, once more)")
        time.sleep(RETRY_WAIT_S)
        return ask()


def _json(url: str, body: dict | None = None) -> dict:
    req = urllib.request.Request(
        url, data=None if body is None else json.dumps(body).encode(),
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def locked(text: str) -> list[tuple[str, str]]:
    return re.findall(r"^([a-z0-9][a-z0-9-]*)==([^\s;]+)", text, re.M)


def python_holes(lock: str) -> list[Hole]:
    packages = locked((ROOT / lock).read_text())
    answer = _twice(lambda: _json(f"{OSV}/querybatch", {"queries": [
        {"package": {"ecosystem": "PyPI", "name": n}, "version": v}
        for n, v in packages]}))["results"]
    if (len(answer) != len(packages)
            or any("next_page_token" in result for result in answer)):
        raise RuntimeError("not the whole answer")
    found = []
    for (name, version), result in zip(packages, answer):
        for vuln in result.get("vulns", []):
            known = _twice(lambda: _json(f"{OSV}/vulns/{vuln['id']}"))
            if not known.get("withdrawn"):
                found.append(Hole(f"{name} {version}",
                                  (vuln["id"], *known.get("aliases", []))))
    return found


def npm_audit(folder: str) -> dict:
    out = subprocess.run(
        ["npm", "audit", "--omit=dev", "--package-lock-only", "--json"],
        cwd=ROOT / folder, capture_output=True, text=True, timeout=180).stdout
    answer = json.loads(out)     # exit code 1 means hits as well as errors
    if "vulnerabilities" not in answer:
        raise RuntimeError("npm audit gave no answer")
    return answer


def npm_holes(folder: str) -> list[Hole]:
    found = {}
    for package in _twice(lambda: npm_audit(folder))["vulnerabilities"].values():
        for via in package["via"]:
            # A name instead: the hole of a package below, listed there.
            if isinstance(via, dict) and via["severity"] in ("high", "critical"):
                name = f"{folder}: {via['name']}"
                found[via["url"]] = Hole(name, (via["url"].rsplit("/", 1)[-1],))
    return list(found.values())


def in_our_code(pattern: str) -> bool:
    code = subprocess.run(["git", "grep", "-qE", "-e", pattern, "--", *CODE],
                          cwd=ROOT).returncode
    if code > 1:
        raise RuntimeError("git grep failed")
    return code == 0


def still_right(entry: dict, today: datetime.date) -> bool:
    return (entry.get("until", today) >= today
            and not ("unused" in entry and in_our_code(entry["unused"])))


def main() -> int:
    today = datetime.datetime.now(datetime.timezone.utc).date()
    entries = tomllib.loads((ROOT / LOOKED_AT).read_text())["looked_at"]
    known = {i for e in entries if still_right(e, today) for i in e["ids"]}
    holes: list[Hole] = []
    failed = False
    for what, ask in [*((f, lambda f=f: python_holes(f)) for f in LOCKS),
                      *((f, lambda f=f: npm_holes(f)) for f in NPM)]:
        try:
            found = ask()
        except Exception as e:
            failed = True
            print(f"::error title=Package watch could not run::{what}: "
                  f"{type(e).__name__}. Run it again.")
            continue
        print(f"{what}: {len(found)} known")
        holes += found
    new = [h for h in holes if not known.intersection(h.ids)]
    for h in holes:
        print(f"  {'NEW      ' if h in new else 'looked at'} {h.package} {h.ids[0]}")
    if new:
        names = ", ".join(f"{h.package} {h.ids[0]}" for h in new)
        print(f"::error title=Known hole in a package::{names}. "
              "What to do: OPERATIONS.md, under this title.")
    if not failed:
        met = {i for h in holes for i in h.ids}
        for gone in sorted({i for e in entries for i in e["ids"]} - met):
            print(f"no longer met, can go from {LOOKED_AT}: {gone}")
    return 1 if new or failed else 0


if __name__ == "__main__":
    sys.exit(main())
