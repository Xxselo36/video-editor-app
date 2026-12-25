"""Ops inspect: why are uploads refused? Prints GET /admin/capacity.

Reads the live backend's /admin/capacity (X-Admin-Token) and prints the
disk of CLEO_TMP_ROOT, what the jobs in flight reserve, what a
10-minute upload of 0.5–4 GB needs and whether it fits now, the
in-flight entries, the upload-start rate, the CLEO_* limits in effect
(with whom they hold), the states of the providers' API keys and the
newest upload refusals (upload_refused events) — then a short
diagnosis, how jobs ended today, the task queue, and whether signing in
works and somebody holds access (GET /admin/overview).

It also asks whom the server believes: the limits per address go by the
header X-Real-IP, which the edge in front of the backend is said to set
itself. So this sends one with a made-up address, and the server says
what kind of address it got to see.

Env: CLEO_ADMIN_TOKEN (required), CLEO_API (default
https://api.cleocuts.com).

Logs are public (the repo is): only numbers, flags and snake_case codes
are printed — never the token, user ids or their hashes ("who"), job ids
or response bodies. Exit 1 when the endpoint can't be read.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

API = os.environ.get("CLEO_API", "https://api.cleocuts.com").rstrip("/")
RETRY_WAIT_S = 30
# Reserved for documentation (RFC 5737): nobody has it.
MADE_UP_ADDRESS = "192.0.2.77"
_CODE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
# An exception's class name, as the report gives errors (TimeoutError).
_EXC = re.compile(r"^[A-Z][A-Za-z0-9]{0,63}$")
# The fields of a refusal that are printed ("who" never is).
REFUSAL_COLUMNS = ("age_s", "where", "code", "cause", "status", "size_gb",
                   "seconds", "free_gb", "reserved_gb", "need_gb", "n_upload",
                   "n_analyze", "n_render")
# Two causes answer server_busy (None: recorded before the cause was).
BUSY = {
    "queue": "QUEUE: {} refusal(s) server_busy (CLEO_MAX_QUEUE).",
    "sign_in": "SIGN-IN: {} refusal(s) server_busy: the sign-in service "
               "could not confirm an address (its key: above). Not the "
               "queue.",
    None: "BUSY: {} refusal(s) server_busy without a cause (older): the "
          "queue was full, or an address could not be confirmed."}
# Whom a limit holds, where not every caller (the report's limit_scope;
# this for a backend from before it).
LIMIT_SCOPE = {"CLEO_MAX_ACTIVE_PER_USER": "signed_in_only"}
SCOPE_TEXT = {"signed_in_only": "signed-in only: no cap per anonymous "
                                "visitor, OPERATIONS.md"}
# What a provider key's state means (GET /status: anthropic_key, groq_key).
KEY_TEXT = {"ok": "ok", "missing": "MISSING (env var not set)",
            "rejected": "REJECTED by the provider (401/403)",
            "error": "check failed (network / provider), not known",
            "unchecked": "not checked yet"}


def safe(value) -> str:
    """A value as printed: numbers, flags and codes; anything else '?'."""
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (int, float)):
        return f"{value:g}" if isinstance(value, float) else str(value)
    if isinstance(value, str) and _CODE.match(value):
        return value
    return "?"


def exc(value) -> str:
    """An error as printed: an exception's class name (TimeoutError), else
    as safe() prints it."""
    if isinstance(value, str) and _EXC.match(value):
        return value
    return safe(value)


def summary(line: str) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def get_capacity(token: str, *, sleep=time.sleep) -> tuple[int, dict | None]:
    """GET /admin/capacity as the admin (see get), from an address that is
    made up."""
    return get(token, "/admin/capacity", sleep=sleep,
               headers={"X-Real-IP": MADE_UP_ADDRESS})


def get(token: str, path: str, *, sleep=time.sleep,
        headers: dict | None = None) -> tuple[int, dict | None]:
    """GET an admin path; one retry after RETRY_WAIT_S for network errors
    and 5xx. (status, parsed body or None)."""
    last = ""
    for attempt in (1, 2):
        req = urllib.request.Request(API + path, headers={
            "X-Admin-Token": token, "Accept": "application/json",
            "User-Agent": "cleocuts-ops-inspect", **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return r.status, json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code < 500:
                return e.code, None
            last = f"HTTP {e.code}"
        except (urllib.error.URLError, OSError) as e:
            last = type(getattr(e, "reason", e)).__name__
        except ValueError:
            return 0, None
        if attempt == 1:
            print(f"{path}: {last}, retrying in {RETRY_WAIT_S} s", flush=True)
            sleep(RETRY_WAIT_S)
    print(f"{path} failed twice ({last})", flush=True)
    return 0, None


def codes_text(by_code) -> str:
    """{code: count} as "code n, code n" (codes and numbers only)."""
    if not isinstance(by_code, dict) or not by_code:
        return "none"
    return ", ".join(f"{exc(k)} {safe(v)}" for k, v in by_code.items())


def reliability(m) -> list[str]:
    """GET /admin/metrics?days=1: analyses and renders that ended, with
    the failure codes (job_events, so deleted jobs count too)."""
    lines = ["== analyses and renders (last 24 h) =="]
    if not isinstance(m, dict):
        return lines + ["  not available"]
    a, r = m.get("analysis") or {}, m.get("render") or {}
    lines.append(f"  analyses: {safe(a.get('done'))} done, {safe(a.get('failed'))} "
                 f"failed, {safe(a.get('user_caused'))} refused for the "
                 f"upload itself; failures: {codes_text(a.get('by_code'))}")
    lines.append(f"  renders: {safe(r.get('done'))} done, {safe(r.get('failed'))} "
                 f"failed; failures: {codes_text(r.get('by_code'))}; wall time "
                 f"p50 {safe(r.get('p50_wall_s'))} s, p90 {safe(r.get('p90_wall_s'))} s")
    return lines


def queue(q) -> list[str]:
    """GET /admin/queue: per kind queued / running / limit, the oldest
    waiting task, breakers that are not closed, the leadership."""
    lines = ["== task queue now =="]
    if not isinstance(q, dict):
        return lines + ["  not available"]
    for kind, k in (q.get("kinds") or {}).items():
        if not isinstance(k, dict):
            continue
        lines.append(f"  {safe(kind)} ({safe(k.get('executor'))}): queued "
                     f"{safe(k.get('queued'))} (oldest {safe(k.get('oldest_queued_s'))} s), "
                     f"running {safe(k.get('running'))}/{safe(k.get('limit'))}")
    opened = [(p, b) for p, b in (q.get("breakers") or {}).items()
              if isinstance(b, dict) and b.get("state") != "closed"]
    for p, b in opened:
        lines.append(f"  breaker {safe(p)}: {safe(b.get('state'))}, opened "
                     f"{safe(b.get('opens'))} time(s), reason {exc(b.get('reason'))}")
    if not opened:
        lines.append("  breakers: all closed")
    lines.append(f"  this process leads the queue: {safe(q.get('leader') is not None)}")
    return lines


def diagnose(c: dict) -> list[str]:
    """Plain-language findings from the report (codes and numbers)."""
    out: list[str] = []
    recent = (c.get("refusals") or {}).get("recent") or []
    codes = {}
    for r in recent:
        codes[r.get("code")] = codes.get(r.get("code"), 0) + 1
    disk = [r for r in recent if r.get("code") == "server_storage_full"]
    if disk:
        r = disk[0]
        out.append(
            f"DISK: {len(disk)} of the last {len(recent)} refusals are "
            f"server_storage_full; newest: {safe(r.get('size_gb'))} GB upload "
            f"needed {safe(r.get('need_gb'))} GB, {safe(r.get('free_gb'))} GB "
            f"free, {safe(r.get('reserved_gb'))} GB reserved by jobs in "
            "flight (+ CLEO_MIN_FREE_GB).")
        if not r.get("seconds"):
            out.append("  that refusal had no video length: the old "
                       "CLEO_DISK_FACTOR x size estimate applied.")
    total = (c.get("tmp_root") or {}).get("total_gb")
    fits = [] if on_modal(c) else c.get("fits_now") or []
    too_big = [f["size_gb"] for f in fits if not f.get("fits")]
    if too_big:
        out.append(f"ROOM: right now a 10-min upload of {safe(min(too_big))} GB "
                   f"or more does not fit (volume {safe(total)} GB, room "
                   f"{safe(c.get('room_gb'))} GB).")
    if codes.get("too_many_uploads"):
        out.append(f"RATE: {codes['too_many_uploads']} refusal(s) "
                   "too_many_uploads (CLEO_UPLOAD_INITS_PER_HOUR).")
    busy = [r.get("cause") for r in recent if r.get("code") == "server_busy"]
    out += [text.format(busy.count(cause)) for cause, text in BUSY.items()
            if cause in busy]
    if codes.get("beta_full_today"):
        out.append(f"SPEND CAP: {codes['beta_full_today']} refusal(s) "
                   "beta_full_today (CLEO_SPEND_CAP_USD_PER_DAY reached).")
    entries = (c.get("inflight") or {}).get("entries") or []
    stale = [e for e in entries
             if not e.get("has_thread") and (e.get("age_s") or 0) > 600]
    if stale:
        out.append(f"LEAK?: {len(stale)} upload entr(y/ies) without a worker "
                   "older than 10 min (swept after CLEO_UPLOAD_ENTRY_TTL_S).")
    if not out:
        out.append("No refusal pattern found in the recorded events.")
    return out


def address(a) -> list[str]:
    """Whose word the visitor's address is: what became of the made-up one
    this script sent (kinds of addresses only, never one)."""
    lines = ["== the visitor's address (X-Real-IP) =="]
    if not isinstance(a, dict):
        return lines + ["  not reported (a backend older than this check)"]
    got = a.get("x_real_ip")
    lines.append(f"  sent a made-up one, the server saw: {safe(got)} (the "
                 f"connection: {safe(a.get('connection'))})")
    if got == "made_up":
        lines.append("  ADDRESS: the edge did not put the visitor's own in "
                     "its place (OPERATIONS.md, Ops inspect)")
    elif got == "public":
        lines.append("  fine: the edge put the visitor's own in its place")
    else:
        lines.append("  ADDRESS: the edge names no visitor (OPERATIONS.md, "
                     "Ops inspect)")
    return lines


def ceilings(c) -> list[str]:
    """What the ceilings of requests, of saves and of reads have refused."""
    lines = ["== ceilings (since this backend started) =="]
    if not isinstance(c, dict):
        return lines + ["  not reported (a backend older than this check)"]
    asked, saved, read = (c.get(k) or {} for k in ("requests", "saves", "reads"))
    lines.append(f"  requests: {safe(asked.get('refused'))} refused "
                 f"(CLEO_MAX_REQUESTS_PER_MIN), {safe(asked.get('addresses'))} "
                 f"address(es) remembered, {safe(asked.get('people'))} "
                 "account(s) at a full address went on")
    lines.append(f"  saves: {safe(saved.get('refused'))} refused "
                 f"(CLEO_SAVE_MB_PER_MIN), {safe(saved.get('accounts'))} "
                 "account(s) remembered")
    lines.append(f"  reads: {safe(read.get('refused'))} refused "
                 f"(CLEO_READ_MB_PER_MIN), {safe(read.get('accounts'))} "
                 "account(s) remembered")
    return lines


def places(p) -> list[str]:
    """Which regions the API and the buckets stand in."""
    lines = ["== places =="]
    if not isinstance(p, dict):
        return lines + ["  not reported (a backend older than this check)"]
    for name, code in sorted(p.items()):
        lines.append(f"  {safe(name)}: {exc(code)}")
    return lines


def report(c: dict) -> list[str]:
    lines: list[str] = []
    tmp, work = c.get("tmp_root") or {}, c.get("work_root") or {}
    lines.append("== disk (CLEO_TMP_ROOT, where analyses write) ==")
    lines.append(f"total {safe(tmp.get('total_gb'))} GB, used "
                 f"{safe(tmp.get('used_gb'))} GB, free "
                 f"{safe(tmp.get('free_gb'))} GB; same disk as the work root: "
                 f"{safe(tmp.get('same_disk_as_work_root'))} (work root free "
                 f"{safe(work.get('free_gb'))} GB)")
    lines.append(f"reserved by jobs in flight {safe(c.get('reserved_gb'))} GB; "
                 f"room for a new upload {safe(c.get('room_gb'))} GB; proxy "
                 f"cache {safe(c.get('proxy_cache_gb'))} GB")
    lines.extend(analyses(c.get("work")))
    lines.append("== a 10-minute 1080p upload now ==")
    if on_modal(c):
        lines.append("  not limited by this disk: the analyses run on Modal")
    for f in [] if on_modal(c) else c.get("fits_now") or []:
        lines.append(f"  {safe(f.get('size_gb'))} GB: needs "
                     f"{safe(f.get('need_gb'))} GB -> "
                     f"{'fits' if f.get('fits') else 'REFUSED (507)'}")
    inf = c.get("inflight") or {}
    lines.append("== in flight (this process) ==")
    lines.append(f"uploads {safe(inf.get('n_upload'))}, analyses "
                 f"{safe(inf.get('n_analyze'))}, renders "
                 f"{safe(inf.get('n_render'))}; reservations "
                 f"{safe(inf.get('reserved_gb'))} GB")
    for e in inf.get("entries") or []:
        lines.append(f"  {safe(e.get('kind'))}: {safe(e.get('age_s'))} s old, "
                     f"{safe(e.get('need_gb'))} GB, worker thread "
                     f"{safe(e.get('has_thread'))}")
    rate = c.get("init_rate") or {}
    # CLEO_UPLOAD_INITS_PER_HOUR counts every way an upload starts.
    lines.append("== upload starts (last hour: multipart inits, presigned "
                 "PUTs, form uploads) ==")
    lines.append(f"limit {safe(rate.get('limit_per_hour'))}/h per caller; "
                 f"{safe(rate.get('events'))} start(s) by "
                 f"{safe(rate.get('keys'))} caller(s), at most "
                 f"{safe(rate.get('max_per_key'))} by one")
    lines.append("== limits in effect ==")
    scope = c.get("limit_scope") or LIMIT_SCOPE
    for k, v in sorted((c.get("limits") or {}).items()):
        if re.match(r"^CLEO_[A-Z0-9_]+$", str(k)):
            note = scope.get(k) if isinstance(scope, dict) else None
            lines.append(f"  {k} = {safe(v)}"
                         + (f" ({SCOPE_TEXT.get(note, safe(note))})"
                            if note else ""))
    lines.extend(ceilings(c.get("ceilings")))
    lines.extend(address(c.get("caller_address")))
    lines.extend(keys(c.get("keys")))
    lines.extend(places(c.get("places")))
    ref = c.get("refusals") or {}
    by_code = ref.get("by_code") or {}
    lines.append("== upload refusals ==")
    for label in ("24h", "7d"):
        counts = by_code.get(label) or {}
        lines.append(f"  {label}: " + (", ".join(
            f"{safe(k)} {safe(n)}" for k, n in sorted(counts.items()))
            or "none"))
    recent = ref.get("recent") or []
    callers = len({r.get("who") for r in recent if r.get("who")})
    lines.append(f"  newest {len(recent)} (from {callers} caller(s)), newest "
                 "first:")
    lines.append("  " + " | ".join(REFUSAL_COLUMNS))
    for r in recent:
        lines.append("  " + " | ".join(safe(r.get(k)) for k in REFUSAL_COLUMNS))
    lines.extend(database(c.get("database")))
    lines.extend(storage_rule(c.get("storage_rule")))
    lines.append("== diagnosis ==")
    lines.extend(diagnose(c))
    return lines


def on_modal(c: dict) -> bool:
    """The analyses run on Modal (CLEO_EXECUTOR_INGEST=modal with the task
    queue): Railway never downloads an upload, and its disk limits none."""
    w = c.get("work")
    return isinstance(w, dict) and bool(w.get("queue")) and w.get("ingest") == "modal"


def analyses(w) -> list[str]:
    """Where an upload's analysis runs, and how many run and wait."""
    lines = ["== where uploads are analysed =="]
    if not isinstance(w, dict):
        return lines + ["  not reported (a backend older than this check)"]
    where = {"local": "Railway (this disk)", "modal": "Modal (not on this disk)"}
    lines.append(f"  analyses run on {where.get(w.get('ingest'), safe(w.get('ingest')))}; "
                 f"task queue {safe(w.get('queue'))}: {safe(w.get('running_ingest'))} "
                 f"at once, up to {safe(w.get('max_queue'))} waiting")
    if w.get("speech"):     # backend/ears.py
        who = {"groq": "Groq", "own": "our own (cleocuts-ears), Groq as the reserve"}
        lines.append("  speech recognition: "
                     f"{who.get(w['speech'], safe(w['speech']))}")
    return lines


def keys(k) -> list[str]:
    """The providers' API keys of the API process (states only)."""
    lines = ["== provider keys (Railway) =="]
    if not isinstance(k, dict):
        return lines + ["  not reported (a backend older than this check)"]
    for provider, state in sorted(k.items()):
        lines.append(f"  {safe(provider)}: "
                     f"{KEY_TEXT.get(state, safe(state))}")
    return lines


def database(d) -> list[str]:
    """The database and its nightly backups in R2 (counts and ages)."""
    lines = ["== database and backups =="]
    if not isinstance(d, dict):
        return lines + ["  not reported (a backend older than this check)"]
    if d.get("error"):
        return lines + [f"  report failed: {exc(d.get('error'))}"]
    lines.append(f"  database: {safe(d.get('backend'))}")
    b = d.get("backups")
    if not isinstance(b, dict):
        lines.append("  nightly backups to R2: none (they run with Postgres only)")
    elif not b.get("r2"):
        lines.append("  nightly backups to R2: none (R2 is not configured)")
    else:
        lines.append(f"  nightly backups to R2: {safe(b.get('count'))} dump(s), "
                     f"newest {safe(b.get('newest_age_d'))} d old, oldest "
                     f"{safe(b.get('oldest_age_d'))} d old, kept "
                     f"{safe(b.get('keep_days'))} d; last run finished "
                     f"{safe(b.get('last_ok_age_h'))} h ago")
        for k in ("error", "state_error"):
            if b.get(k):
                lines.append(f"  {k}: {exc(b.get(k))}")
    if d.get("backend") == "postgres":  # on SQLite the file is the database
        lines.append(sqlite_copy(d.get("sqlite_copy")))
    return lines


def storage_rule(r) -> list[str]:
    """The storage rule (DEPLOY.md 14) and what its last sweep deleted or,
    in report mode, would delete."""
    lines = ["== storage rule =="]
    if not isinstance(r, dict):
        return lines + ["  not reported (a backend older than this check)"]
    lines.append(f"  CLEO_STORAGE_RULE = {safe(r.get('rule'))}: "
                 f"{safe(r.get('edit_days'))} days to edit, finished videos "
                 f"{safe(r.get('keep_days'))} days")
    last = r.get("last_sweep")
    if not isinstance(last, dict):
        return lines + ["  no sweep yet since the backend started, or the "
                        "rule is off"]
    does = "deleted" if last.get("rule") == "on" else "would delete"
    lines.append(f"  last sweep {safe(last.get('age_s'))} s ago {does}:")
    for why, text in (("never_exported", "never exported"),
                      ("editing_over", "recordings of exported projects"),
                      ("video_over", "finished videos")):
        one = last.get(why) or {}
        lines.append(f"    {text}: {safe(one.get('projects'))} project(s), "
                     f"{safe(one.get('gb'))} GB")
    lines.append(f"    failed: {safe(last.get('failed'))}")
    return lines


def few(n) -> str:
    """How many accounts, for a public log: exact up to nine."""
    if isinstance(n, int) and not isinstance(n, bool) and n > 9:
        return "10 or more"
    return safe(n)


def access(o) -> list[str]:
    """GET /admin/overview: does signing in work, does anybody hold
    access, and can the sale start (switches, counts and codes only)."""
    lines = ["== sign-in, access and sale =="]
    if not isinstance(o, dict):
        return lines + ["  not available"]
    sw, who = o.get("switches") or {}, o.get("identity") or {}
    lines.append(f"  sign-in {safe(sw.get('auth'))}, access gate "
                 f"{safe(sw.get('access_gate'))}, cost guard "
                 f"{safe(sw.get('cost_guard'))}, billing {safe(sw.get('billing'))}")
    lines.append(f"  addresses looked up at: {safe(who.get('source'))}, owner "
                 f"set: {safe(who.get('owner_configured'))}, failed lookups in "
                 f"the last hour: {safe(who.get('lookup_failures_1h'))}")
    u, b = o.get("users") or {}, o.get("beta") or {}
    lines.append(f"  accounts: {few(u.get('total'))}, seen in 7 days "
                 f"{few(u.get('seen_7d'))}, with access {few(u.get('with_access'))}")
    lines.append(f"  beta list: {few(b.get('pending'))} not signed in yet, "
                 f"{few(b.get('active'))} active, {few(b.get('expired'))} over, "
                 f"{few(b.get('removed'))} removed")
    warned = [safe(w.get("code")) for w in o.get("warnings") or []
              if isinstance(w, dict)]
    lines.append(f"  warnings on the dashboard: {', '.join(warned) or 'none'}")
    sale = o.get("sale")
    if isinstance(sale, dict):
        missing = [safe(m) for m in sale.get("missing") or []]
        lines.append(f"  sale: {safe(sale.get('state'))} ({safe(sale.get('mode'))}"
                     f"), missing: {', '.join(missing) or 'nothing'}")
    else:
        lines.append("  sale: not set up (no Stripe key)")
    return lines


def sqlite_copy(s) -> str:
    """The SQLite file the cutover to Postgres left on the volume."""
    head = "  SQLite file from before the cutover: "
    if not isinstance(s, dict):
        return head + "not reported"
    if s.get("error"):
        return head + f"report failed: {exc(s.get('error'))}"
    if s.get("file"):
        text = f"present, {safe(s.get('size_mb'))} MB"
        if s.get("copied"):
            text += (f", cut over {safe(s.get('cut_over_age_d'))} d ago, "
                     f"removed after {safe(s.get('keep_days'))} d")
        else:
            text += " (not copied by a cutover: it stays)"
        return head + text
    if s.get("removed_age_d") is not None:
        return head + (f"removed {safe(s.get('removed_age_d'))} d ago "
                       f"({safe(s.get('removed_mb'))} MB)")
    return head + ("none (the marker file stays)" if s.get("marker")
                   else "none")


def main() -> int:
    token = os.environ.get("CLEO_ADMIN_TOKEN", "")
    if not token:
        print("::error title=Ops inspect not configured::The CLEO_ADMIN_TOKEN "
              "repo secret is not set.", flush=True)
        return 1
    status, body = get_capacity(token)
    if status != 200 or not isinstance(body, dict):
        print(f"/admin/capacity: HTTP {status or 'error'} (404: the backend "
              "is older than this check or CLEO_ADMIN_TOKEN is unset there; "
              "401: the secret differs from Railway's)", flush=True)
        return 1
    lines = report(body)
    _, metrics = get(token, "/admin/metrics?days=1")
    _, q = get(token, "/admin/queue")
    _, o = get(token, "/admin/overview")
    lines += reliability(metrics) + queue(q) + access(o)
    for line in lines:
        print(line, flush=True)
    summary("```\n" + "\n".join(lines) + "\n```")
    return 0


if __name__ == "__main__":
    sys.exit(main())
