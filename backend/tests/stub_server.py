#!/usr/bin/env python3
"""Stub backend for the web e2e suites (web/e2e) and screenshot runs.

The CURRENT backend (backend.main) on a throwaway database and work
root, with the expensive parts faked and a test API to create jobs:

* Analysis: a new upload walks through the real stage messages
  (STUB_ANALYSIS_SECONDS, default 6 s) and lands in review with the
  speech clip of stub_media.py (landscape when the upload's settings ask
  for landscape, or keep the original's frame of a landscape upload).
  The real worker path runs around it: POST /jobs (the upload's length
  stored with the job), slots, its start (analysis_started_at),
  workspace, storing mezz / proxy / preview
  (backend.main._store_analysis), commit.
* Rendering: pipeline.render_to_keys is replaced — stage messages, then
  the clip's VP8 proxy stored as the rendered formats (or a failure, per
  job). Social captions are canned. No Groq / Claude / Modal is called.
* Edit document (UT3): every analysed or seeded review job gets a doc
  (backend/doc.py) from its clip's words — the speech clip's word
  timings (fillers flagged), the grid clip's lines split into words — so
  GET / PATCH /jobs/{id}/doc answer as for a real new job (the backend's
  own routes). Seed option `doc: false` makes a job from before the doc
  (404 no_doc).
* Previews: the real cut preview (pipeline._ffmpeg_cuts_preview) is
  re-encoded to VP8 — Playwright's Chromium plays no H.264/AAC — and
  cached by source content + segments, so seeding is fast.
* Filmstrips (UX7b): the real sprite (pipeline.make_filmstrip) of the
  clip's proxy, cached per clip, stored by the real analysis store.
* src.plugin_api and plugins.premiere.video_editor_premiere (analysis
  and burn; heavy imports) are replaced by empty modules: nothing here
  runs them.

Test API (only this script registers it; never part of the backend):

  POST /_test/seed/{seed}   body: options (all optional) → {"id", …}
       seeds: review (grid clip — the editor suites' timings),
              review_speech, review_land, review_long (the speech clip
              with a ~30-minute podcast's 10 000 words in its doc: the
              Text tab's long-transcript state, §1.7 row 21),
              render_failed, analyzing,
              queued, rendering, error, err_no_speech (refunded),
              err_unreadable, done, done_land, edited (in review again
              after an export: outputs kept), projects_all_expired (a
              job deleted after its retention — the id answers 404,
              §1.7 row 16) (the §1.7 state matrix
              grows here: later packages add seeds; the upload
              refusals no_video / no_audio / video_too_short are the
              real backend's answers to the media below)
       options: filename, owner (a user id: the job's owner_id),
              age_s (created that long ago), clip ("grid" | "speech"),
              orientation ("portrait" | "landscape"), settings (dict),
              caption_preset, doc (false: no edit document),
              poster (false: no first-frame poster, as before UT5),
              ai_cuts ([[start, end, kind], …] source seconds,
                       review_speech: more analysis cuts — "voice_cmd" a
                       Cleo-cut take, "filler" a repeat / stutter range
                       whose words get cut: "filler"),
              extra_words ([{text, start, end, nospeech?}, …]: more
                       transcribed words, e.g. one in a pause the speech
                       detection called silence),
              whisper_times (true: the speech clip's doc words with
                       Whisper-like times — about 100 ms early, touching
                       where the pause is short — instead of their true
                       sound extents; stub_media.whisper_like),
              doc_version (review seeds: the edit document's v, e.g. 2 for
                       a project made before doc version 3),
              language (review_speech: the language heard in the video, e.g.
                       "th": its doc is built for it, without captions),
              texts ({index: text}, review seeds: words of the doc that
                       say something else, e.g. {"4": "CO₂"}),
              warnings (review_speech: job.audio_warnings, e.g.
                       ["video_incomplete"]),
              format_warning (e.g. "smartcam_failed", UX6),
              filmstrip (false: a job from before UX7b — none until GET
                       /jobs/{id}/filmstrip makes it from the stored proxy),
              first_preview (false, review seeds: no preview/v1, as
                       analysed with CLEO_PROXY_VIDEO=direct — preview_version
                       0 until GET /preview-video or POST /jobs/{id}/preview
                       builds it),
              proxy: "off"   has_proxy false, proxy-video 404 (as without
                             direct playback, the default)
                     "on"    has_proxy true, proxy-video plays
                     "probe" has_proxy not reported (older backend),
                             proxy-video plays
                     "probe-none"  not reported, proxy-video 404
                     "real"  the backend's own answer (R2 mode: 307)
              fps, proxy_fps (review seeds, e.g. 60 and 30: a video of 60
                             fps whose proxy has every second frame — the
                             stub's clips are 30 fps, so they are that
                             proxy. fps alone: only the answers say it, a
                             proxy too fast for the players whose preview
                             a save doesn't rebuild: the player asks)
              peaks: "redirect"  /peaks answers a 307 to another origin
                             (the R2 redirect the editor's fetch can't
                             follow); default: peaks.bin of the clip
              render: "ok" | "fail" | "characters" (the captions have the
              Hebrew word STUB_WORD, which no caption font can draw);
              render_seconds; slow_rebuild (s
              every /edit-segments waits before its rebuild)
              renders_ok (UX11: successful exports so far)
              video_size ([w, h] of the mezz, the export quality's
                             ceiling; null: an old job without it;
                             default the phone frame 1080x1920 / 1920x1080)
              span: {text?, fail?, seconds?} (backlog #20: what POST
                             /jobs/{id}/transcribe-span "hears"; no Groq)
              spec: "ready"  (UX11, review seeds) a finished speculative
                             render of the job as analysed: an export
                             without changes is instant
              exported_ago_s (done seeds, edited: the last export was that
                             long ago; its dates under CLEO_STORAGE_RULE)
              video: false   (done seeds: exported, but its finished video
                             is missing: has_output false)
              sweep: true    (under CLEO_STORAGE_RULE=on: the storage
                             rule's own sweep runs once then, over every
                             project of the stub that is due: one exported
                             past its time to edit is left with its
                             finished video, one never exported goes)
  POST /_test/config        {"analysis_seconds": s, "by_filename":
                             {name: {analysis_seconds, clip, proxy, render,
                                     first_preview, …}}}
                            (uploads of that file name; clip: the analysis
                            result, default speech — grid without espeak-ng;
                            an upload's analysis makes no first preview
                            while its proxy mode is "on" / "real", as with
                            CLEO_PROXY_VIDEO=direct — first_preview: true makes
                            one anyway)
                            Phase 2 (the closed beta; phase2_config below):
                            {"reset": true (first: every phase 2 setting
                                     unset, no accounts, beta list, spend,
                                     projects or events, as at the start),
                             "env": {CLEO_ACCESS_GATE / CLEO_COST_GUARD /
                                     CLEO_OWNER_EMAILS / CLEO_STORAGE_RULE /
                                     … (_PHASE2_ENV): value | null},
                             "clear": ["beta", "spend", "users"],
                             "users": [{id, email, verified, seen_ago_s,
                                        created_ago_s}],
                             "beta": [{email, note, added_ago_s,
                                       activated_ago_s, user_id,
                                       used_seconds, removed}],
                             "spend": [{owner, usd, ago_s, stage, test,
                                        railway, modal: of usd}],
                             "failures": [{owner, code, kind, ours, ago_s,
                                           test}]}
                            → also {"phase2": {env, cleared, seeded}};
                            placeholder addresses only (example.com, .test,
                            …), 400 for anything else (nothing applied).
                            Selling (stub_selling.py; needs --auth):
                            {"selling": {
                              "on": true (a live key and everything else a
                                    deployment needs to sell, and the owner
                                    has started the sale) | "ready" (the same,
                                    not started: for testers) | "sandbox" (a
                                    test key: only CLEO_BILLING_TESTERS may
                                    order) | false (billing off again),
                              "env": {CLEO_SALE_PAUSED, CLEO_BILLING_ENFORCE,
                                    … (_SELLING_ENV): value | null; another
                                    CLEO_OPERATOR_HOURS is another order page
                                    than the one that is open (409
                                    texts_changed); and null for one the sale
                                    needs (_SALE_NEEDS): without
                                    CLEO_OPERATOR_PHONE it is closed, reason
                                    "operator", without RESEND_API_KEY
                                    "mail", without STRIPE_PRICE_PRO that
                                    plan is},
                              "stripe": {down, offline (true: no call gets an
                                    answer), unheard (true: what it tells the
                                    webhook gets lost), needs_approval (a
                                    bigger plan waits for the bank),
                                    card_declined,
                                    refund_status: "succeeded" | "pending" |
                                    "failed", refuse: {"POST /v1/refunds":
                                    500, …}: a part of such a call → its
                                    status, {} none},
                              "mail": {down, offline, refuse: [422,
                                    "validation_error"] | null, only_sends
                                    (the key has "Sending access")},
                              "clerk": {down, keeps (it says who is there,
                                    but falls silent when it is to delete
                                    somebody: a deletion that waits), back
                                    (true: it has everybody again who was
                                    gone)}: asked when an account with an id
                                    like Clerk's ("user_…") is deleted; also
                                    while nothing is sold,
                              "customers": [{id, state, plan: "pro", days}]
                                    (stub_selling.STATES: open, paid, active,
                                    ending, unpaid, smaller, asking, changed,
                                    credited, withdrawn, former, bounced;
                                    ordered
                                    `days` ago, 0 to 27, where it isn't the
                                    state that says when; the account's
                                    address is <id>@example.com),
                              "cases": [kinds] | "all": rows for the owner's
                                    list, one of each kind (declarations.
                                    NEEDS)}}
                            Customers and cases come about while everything
                            works; env, stripe, mail and clerk hold from then
                            on.
                            → also {"selling": {on: "live" | "sandbox" |
                            null, sale: why it is closed, customers: {id:
                            their newest order's id}, cases: {kind: id}}}.
                            {"reset": true} ends it, too: billing off, no
                            orders, contracts, declarations, refunds, mails
                            or credits, both services as new.
                            Phase 2 and selling hold for the whole process: a
                            suite that changes them runs alone
                            (web/e2e/support/fixtures.ts sees to it, and
                            resets them after each test).
  GET  /_test/job/{id}      the job with internals (keys, owner, sizes)
  GET  /_test/media/{name}  a stub clip for uploads: grid.mp4,
                            speech.mp4, speech_land.mp4, long.webm (31 min),
                            portrait.webm / landscape.webm (4 s, VP8: the
                            browser reads their frame),
                            and ones POST /jobs refuses: audio.m4a
                            (no_video), silent.mp4 and silent.webm (no_audio;
                            the page itself refuses the MP4), short.mp4
                            (video_too_short)
  GET  /_test/info          mode, R2 endpoint, seeds, phase2 {access_gate,
                            cost_guard, owner_configured}, selling {on, sale}
  POST /_test/loop          {"ahead_s": 0} one round of the contracts' minute
                            loop (no thread runs it here), as if that many
                            seconds had gone by: 60 sends the mails that
                            wait, 90000 ends an unpaid order
  POST /_test/later         {"days": 32} from now on, until the reset, it is
                            that many days later for the server and at Stripe:
                            a paid month that is over by then is charged anew
                            or was the last one → {now}
  GET  /_test/mails         ?to=<address>: the mails that went out, oldest
                            first [{id, to, subject, text, html, attachments:
                            [{name, size, sha256}]}]
  GET  /_test/customer/{id} an account as we and as Stripe have it: {plan:
                            what it may use now, orders: [{id, kind, state,
                            plan, end_reason}], stripe: [{status, plan,
                            ends_at, paid, back}]} (cents)
  /_test/stripe/…           pages in the place of Stripe's; the addresses the
                            server gives out lead there. Their buttons are
                            data-testid stripe-<do>:
                              pay/{session}: pay, bank (it asks first: then
                                pay or unproven), refused, back; paid, it
                                goes to the address the server named
                              invoice/{n}: approve, unproven, expire (a
                                change of plan the bank asks about)
                              portal/{customer}: cancel, keep, settle (the
                                month whose payment failed), back
                            What happens there or in a seed is told the
                            webhook at once; what the server did at Stripe by
                            itself with the next of these or the loop.
                            All of these and /_test/config first wait until
                            the server has done what it does after an answer
                            (mails, what Stripe hears of a cancellation).
  GET  /_test/uploads       (R2 mode) open multipart uploads + objects

Run from the repo root (web: NEXT_PUBLIC_BACKEND_URL=http://localhost:8501):

  python backend/tests/stub_server.py [--port 8501]
      [--web-origin http://localhost:3501]   # CORS (also CLEO_ALLOWED_ORIGINS)
      [--auth]   # test auth: CLEO_AUTH_TEST=1, requests carry X-Test-User
      [--r2]     # media + uploads in R2, faked by a moto server on a free
                 # port (CLEO_UPLOAD_MODE=multipart, CLEO_PROXY_VIDEO=direct);
                 # CORS by the bucket's rules only, as R2 answers it

Needs the backend requirements (+ moto for --r2; httpx, which comes with
them), ffmpeg and espeak-ng.
"""
from __future__ import annotations

import argparse
import atexit
import hashlib
import json
import os
import shutil
import signal
import sys
import tempfile
import threading
import time
import types
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
for p in (str(REPO), str(HERE)):
    if p not in sys.path:
        sys.path.insert(0, p)

import stub_media  # noqa: E402


def has_container_signature(head: bytes) -> bool:
    """Do these first bytes of an upload start a media container (MP4 /
    MOV / M4A: an ftyp box; WebM / Matroska: EBML; AVI / WAV: RIFF; Ogg;
    MP3 with ID3; FLAC)? Random bytes don't (the R2 suites' payloads);
    every clip of stub_media does. See stub_probe_remote in main()."""
    return (head[4:8] == b"ftyp" or head[:4] in (b"\x1a\x45\xdf\xa3", b"RIFF", b"OggS", b"fLaC")
            or head[:3] == b"ID3")

SEED_NAMES = ("review", "review_speech", "review_land", "review_long", "render_failed", "analyzing",
              "queued", "rendering", "error", "err_no_speech", "err_unreadable", "done",
              "done_land", "edited", "projects_all_expired")

# What an export stops at with the seed option render: "characters".
STUB_WORD = "שלום"
TIKTOK = {"caption_preset": "clipper", "style": "tight", "voice_triggers": True,
          "remove_fillers": True, "smartcam_enabled": True, "smartcam_format": "portrait",
          "resolution": "1080", "output_formats": ["9:16"]}
PODCAST = {**TIKTOK, "caption_preset": "clean", "style": "smooth", "smartcam_enabled": False,
           "smartcam_format": "landscape", "output_formats": ["16:9", "9:16"]}
SOCIAL = {"caption": "3 mistakes that quietly kill your TikTok reach (and the 10-second fix "
                     "for each) 👇",
          "hashtags": ["tiktoktips", "contentcreator", "creatortips", "growonTikTok", "fyp"]}
HOOKS = [{"key": "hook_1", "title": "Nobody waits ten seconds",
          "reason": "Relatable pattern-interrupt in the first line — strong standalone opener.",
          "start": 5.0, "end": 11.4},
         {"key": "hook_2", "title": "No captions? They're gone.",
          "reason": "Clear takeaway with a punchline; high share and save potential.",
          "start": 19.2, "end": 28.3}]
# Real stages of the analysis (backend/errors.py STAGES) with their
# messages and share of its time. Its passes end at 90 and the cleanup
# after them reports 85, as backend/pipeline.py's do: the real progress
# writer around it keeps the job at 90 (a page never shows less).
STAGES = [("analyze.normalize", "Checking audio…", 1, 1.5),
          ("analyze.normalize", "Preparing video…", 3, 3),
          ("analyze.smartcam", "Preparing preview…", 9, 2),
          ("analyze.transcribe", "Analyzing audio…", 10, 2),
          ("analyze.transcribe", "Transcribing (35%)…", 35, 4),
          ("analyze.transcribe", "Transcribing (62%)…", 62, 4),
          ("analyze.transcribe", "Mapping subtitles…", 90, 3),
          ("analyze.cleanup", "Polishing transcript…", 85, 3),
          ("analyze.cuts", "Building preview…", 95, 3)]


def _parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--port", type=int, default=int(os.environ.get("STUB_PORT") or 8501))
    ap.add_argument("--host", default=os.environ.get("STUB_HOST") or "127.0.0.1")
    ap.add_argument("--web-origin", default=os.environ.get("STUB_WEB_ORIGIN") or "http://localhost:3501")
    ap.add_argument("--auth", action="store_true", default=os.environ.get("CLEO_AUTH_TEST") == "1")
    ap.add_argument("--r2", action="store_true", default=os.environ.get("CLEO_TEST_R2") == "moto")
    return ap.parse_args()


# Phase 2 (backend/access.py, backend/guard.py): the access gate, the cost
# guard, the owner's addresses and their tuning. Dropped from the
# developer's environment: the e2e suites start with every one off and set
# what they test themselves.
_PHASE2_ENV = frozenset({
    "CLEO_ACCESS_GATE", "CLEO_COST_GUARD", "CLEO_OWNER_EMAILS",
    "CLEO_ANON_CLAIM_UNTIL", "CLEO_BETA_MINUTES", "CLEO_BETA_MONTHS",
    "CLEO_IDENTITY_TTL_S", "CLEO_GUARD_USD_PER_MIN", "CLEO_GUARD_DAY_FACTOR",
    "CLEO_GUARD_MONTH_FACTOR", "CLEO_GUARD_DAY_CEILING",
    "CLEO_GUARD_MONTH_CEILING", "CLEO_BREAKER_USD_PER_DAY",
    # the rules per video, and how long a project is kept
    "CLEO_EXPORTS_PER_VIDEO", "CLEO_MIN_CHARGE_SECONDS",
    "CLEO_STORAGE_RULE", "CLEO_EDIT_DAYS", "CLEO_KEEP_DAYS"})


# Selling (stub_selling.py): what a test may set, and what it may only take
# away again. Also dropped from the developer's environment.
_SELLING_ENV = frozenset({
    "CLEO_SALE_PAUSED", "CLEO_REORDER_PAUSE_DAYS", "CLEO_BILLING_ENFORCE",
    "CLEO_BILLING_TESTERS", "CLEO_CONTRACT_NOTICE_TO",
    "CLEO_MAX_MINUTES_LIGHT", "CLEO_OPERATOR_HOURS"})
_SALE_NEEDS = frozenset({
    "RESEND_API_KEY", "CLEO_MAIL_FROM", "STRIPE_PRICE_STARTER",
    "STRIPE_PRICE_PRO", "STRIPE_PRICE_STUDIO", "CLEO_OPERATOR_NAME",
    "CLEO_OPERATOR_STREET", "CLEO_OPERATOR_CITY", "CLEO_OPERATOR_PHONE",
    "CLEO_OPERATOR_EMAIL"})


def _prepare_env(args: argparse.Namespace, tmp: Path) -> None:
    """Environment of a throwaway deployment — before backend.* is imported."""
    for k in list(os.environ):
        # STRIPE_*: a developer's own keys (or .env) must not switch
        # billing on in the e2e runs; _PHASE2_ENV: nor the access gate,
        # the cost guard or an owner; _SELLING_ENV: nor may a sale go by
        # their settings, or a mail out through their key.
        if (k.startswith(("R2_", "MODAL_", "ANTHROPIC", "GROQ", "CLERK_",
                          "STRIPE_", "LEMONSQUEEZY_"))
                or k in ("DATABASE_URL", "CLEO_DB_BACKEND", "CLEO_MEDIA_BACKEND",
                         "CLEO_UPLOAD_MODE", "CLEO_MEDIA_ROOT", "CLEO_ENV",
                         "CLEO_ADMIN_TOKEN", "CLEO_COMP_USERS")
                or k in _PHASE2_ENV | _SELLING_ENV | _SALE_NEEDS):
            del os.environ[k]
    origins = {args.web_origin, args.web_origin.replace("://localhost", "://127.0.0.1")}
    os.environ.update({
        "CLEO_JOB_DB": str(tmp / "jobs.db"),
        "CLEO_WORK_ROOT": str(tmp / "work"),
        "CLEO_TMP_ROOT": str(tmp / "tmp"),
        "CLEO_MIN_FREE_GB": "0",
        # Empty, not unset: load_dotenv must not fill it from a local .env.
        "SENTRY_DSN": "",
        # The real proxy route answers; the stub decides per job (seed option `proxy`).
        "CLEO_PROXY_VIDEO": "direct",
    })
    os.environ.setdefault("CLEO_ALLOWED_ORIGINS", ",".join(sorted(origins)))
    # The e2e suites are written against the caption opt-in (UT4/UT5): the
    # v2 editor shows the UT1 interim overlay, and the live v2 captions
    # only in a browser opened with ?captions=v2 (editor-captions.spec).
    # Explicit, since unset is v2 for every job (captions_v2.engine_default).
    os.environ.setdefault("CLEO_CAPTION_ENGINE", "optin")
    # No cap on the uploads one caller starts per hour (main.py
    # _check_init_rate; production: 20). With auth off the cap is per
    # client address, and every e2e page is 127.0.0.1: a whole R2 run
    # (both projects, the retries of CI) starts far more than that, and the last
    # suites' uploads were refused (429 too_many_uploads) — no part went
    # up. The suites that show that refusal answer it themselves.
    os.environ.setdefault("CLEO_UPLOAD_INITS_PER_HOUR", "0")
    # The suites upload random bytes as videos (resumes, part retries,
    # fingerprints need sizes and contents of their own), and the stub's
    # analysis never reads them: the header probe's certain "no media
    # file" refusal (main.py _refuse_unreadable) would refuse them all.
    # backend/tests cover that refusal.
    os.environ.setdefault("CLEO_REFUSE_UNREADABLE_UPLOADS", "0")
    if args.auth:
        os.environ["CLEO_AUTH_TEST"] = "1"
    else:
        os.environ.pop("CLEO_AUTH_TEST", None)


# ── phase 2 at run time (POST /_test/config) ─────────────────────────
# The closed-beta suites (web/e2e: access, admin) switch the phase 2
# settings of this process and seed what the owner's dashboard shows:
# settings (the names of _PHASE2_ENV only), approved addresses, accounts
# and provider spend. They hold for the whole process — a suite that
# changes them runs alone (web/playwright.config.ts: one worker for the
# auth run of the v2 editor) and resets them after each test.
# Addresses must be placeholders: the suites live in a public repository.

PLACEHOLDER_DOMAINS = ("example.com", "example.net", "example.org")
PLACEHOLDER_TLDS = ("example", "test", "invalid", "localhost")
_SEED_STAGES = ("analyze", "render", "span", "spec_render")
# failures[].kind → the job event it leaves (backend/main.py _record_event).
_SEED_FAILURES = {"analysis": "analysis_failed", "refused": "analysis_refused",
                  "render": "render_failed"}
_CLEARABLE = ("beta", "spend", "users")


class ConfigError(ValueError):
    """A POST /_test/config body the stub refuses (400; nothing applied)."""


def placeholder_address(raw: Any) -> bool:
    """An e-mail address on a domain reserved for examples and tests
    (RFC 2606 / 6761): example.com / .net / .org and their subdomains,
    *.example, *.test, *.invalid, *.localhost."""
    if not isinstance(raw, str) or raw.count("@") != 1:
        return False
    local, domain = raw.strip().split("@")
    domain = domain.lower().rstrip(".")
    if not local or "." not in domain:
        return False
    return (domain in PLACEHOLDER_DOMAINS
            or domain.endswith(tuple("." + d for d in PLACEHOLDER_DOMAINS))
            or domain.rsplit(".", 1)[1] in PLACEHOLDER_TLDS)


def _number(entry: dict, name: str, default: float | None = None) -> float | None:
    value = entry.get(name, default)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        raise ConfigError(f"{name} must be a number >= 0")
    return float(value)


def _object(values: dict, name: str) -> dict[str, Any]:
    value = values.get(name) or {}
    if not isinstance(value, dict):
        raise ConfigError(f"{name} must be an object")
    return dict(value)


def _entries(values: dict, name: str) -> list[dict]:
    items = values.get(name) or []
    if not isinstance(items, list) or not all(isinstance(e, dict) for e in items):
        raise ConfigError(f"{name} must be a list of objects")
    return items


def _account_id(raw: Any, what: str) -> str:
    from backend import auth
    if not isinstance(raw, str) or not auth._TEST_USER_ID.match(raw):
        raise ConfigError(f"{what} must be an account id as X-Test-User names one")
    return raw


def _address(raw: Any, what: str) -> str:
    from backend import identity
    if not placeholder_address(raw) or identity.normalize_email(raw) is None:
        raise ConfigError(f"{what} must be a placeholder address (example.com, .test, …)")
    return raw.strip()


def _check_phase2(values: dict) -> dict[str, Any]:
    """The phase 2 parts of a POST /_test/config body, checked: reset, env
    {name: value}, clear, users, beta, spend, failures. Raises
    ConfigError."""
    reset = values.get("reset", False)
    if not isinstance(reset, bool):
        raise ConfigError("reset must be true or false")
    changes: list[tuple[str, str | None]] = []
    for name, value in _object(values, "env").items():
        if name not in _PHASE2_ENV:
            raise ConfigError(f"env {name!r} is not a phase 2 setting the suites may set")
        if value is not None and (isinstance(value, bool)
                                  or not isinstance(value, (str, int, float))):
            raise ConfigError(f"env {name}: a string, a number or null")
        text = None if value is None or str(value).strip() == "" else str(value).strip()
        if name == "CLEO_OWNER_EMAILS" and text is not None:
            for part in (p for p in text.split(",") if p.strip()):
                _address(part, "every CLEO_OWNER_EMAILS entry")
        changes.append((name, text))
    clear = values.get("clear") or []
    if not isinstance(clear, list) or any(c not in _CLEARABLE for c in clear):
        raise ConfigError(f"clear: a list of {', '.join(_CLEARABLE)}")
    if reset:
        # Unset first (_prepare_env starts the stub with none of them), so
        # the body's own values stand.
        changes = [(name, None) for name in sorted(_PHASE2_ENV)] + changes
        clear = list(_CLEARABLE)
    users = []
    for e in _entries(values, "users"):
        email = e.get("email")
        users.append({"id": _account_id(e.get("id"), "users[].id"),
                      "email": None if email is None else _address(email, "users[].email"),
                      "verified": e.get("verified", True) is not False,
                      "seen_ago_s": _number(e, "seen_ago_s"),
                      "created_ago_s": _number(e, "created_ago_s")})
    beta = []
    for e in _entries(values, "beta"):
        note = e.get("note")
        if note is not None and not isinstance(note, str):
            raise ConfigError("beta[].note must be a string")
        item = {"email": _address(e.get("email"), "beta[].email"), "note": note,
                "user_id": (None if e.get("user_id") is None
                            else _account_id(e["user_id"], "beta[].user_id")),
                "added_ago_s": _number(e, "added_ago_s"),
                "activated_ago_s": _number(e, "activated_ago_s"),
                "used_seconds": _number(e, "used_seconds"),
                "removed": e.get("removed") is True}
        if item["used_seconds"] and item["activated_ago_s"] is None:
            raise ConfigError("beta[].used_seconds needs activated_ago_s (a grant "
                              "counts minutes from its first sign-in)")
        beta.append(item)
    spend = []
    for e in _entries(values, "spend"):
        owner = e.get("owner")
        stage = e.get("stage", "analyze")
        if stage not in _SEED_STAGES:
            raise ConfigError(f"spend[].stage: one of {', '.join(_SEED_STAGES)}")
        spend.append({"owner_id": None if owner is None else _account_id(owner, "spend[].owner"),
                      "usd_providers": _number(e, "usd", 0.0),
                      "usd_railway": _number(e, "railway", 0.0),
                      "usd_modal": _number(e, "modal", 0.0),
                      "ago_s": _number(e, "ago_s", 0.0), "stage": stage,
                      "test": e.get("test") is True})
    failures = []
    for e in _entries(values, "failures"):
        owner, code, kind = e.get("owner"), e.get("code"), e.get("kind", "analysis")
        if kind not in _SEED_FAILURES:
            raise ConfigError(f"failures[].kind: one of {', '.join(_SEED_FAILURES)}")
        if not isinstance(code, str) or not code.strip():
            raise ConfigError("failures[].code must be an error code")
        failures.append({"owner_id": None if owner is None
                         else _account_id(owner, "failures[].owner"),
                         "kind": kind, "code": code.strip(),
                         "ours": e.get("ours") is True,
                         "ago_s": _number(e, "ago_s", 0.0),
                         "test": e.get("test") is True})
    return {"reset": reset, "env": changes, "clear": list(dict.fromkeys(clear)),
            "users": users, "beta": beta, "spend": spend, "failures": failures}


def phase2_config(values: dict) -> dict[str, Any]:
    """Apply the phase 2 parts of a POST /_test/config body, in this
    order, and say what was done:

      reset  true: the stub as it started — every setting of _PHASE2_ENV
             unset, no accounts, beta list, spend, projects or events
             (what the owner's dashboard counts); the rest of the body
             comes on top
      env    {name: value | null}: the access gate, the cost guard, the
             owner's placeholder addresses, the grants' size, the guard's
             tuning (_PHASE2_ENV); null or "" removes one
      clear  ["beta", "spend", "users"]: empty the beta list, the spend
             ledger, the accounts (with their minutes)
      users  [{id, email?, verified?: true, seen_ago_s?, created_ago_s?}]:
             accounts as a sign-in with test auth leaves them
      beta   [{email, note?, added_ago_s?, activated_ago_s?, user_id?,
             used_seconds?, removed?}]: approved addresses, as POST
             /admin/beta adds them; activated_ago_s: its first sign-in
             (the grant's months start then), by user_id; used_seconds:
             charged to the grant in its current month (needs
             activated_ago_s); removed: taken off the list again
      spend  [{owner (an account id, null: anonymous), usd, ago_s?: 0,
             stage?: "analyze", test?: false, railway?: 0}]: provider
             spend in the ledger, as a finished stage books it
      failures [{owner (an account id, null: anonymous), code, kind?:
             "analysis" (else "refused": before the analysis, "render"),
             ours?: false (the worker's `infra` flag of an analysis),
             ago_s?: 0, test?: false}]: videos that failed and are deleted
             since — the event that stays of each, and a booking of 0 USD
             that says whose it was

    Everything is checked first (ConfigError: nothing applied). The
    process's caches (the owner's accounts, the breaker's sum, the daily
    cap's, GET /status's checks) are dropped, so the next request sees
    the change. Returns {"env": the phase 2 settings now, "cleared",
    "seeded": counts}. Logs counts only."""
    plan = _check_phase2(values)
    out: dict[str, Any] = {"cleared": plan["clear"],
                           "seeded": {k: len(plan[k]) for k in
                                      ("users", "beta", "spend", "failures")}}
    if any(plan.values()):
        _apply_phase2(plan)
        print(f"[stub] phase 2: {len(plan['env'])} setting(s), cleared "
              f"{len(plan['clear'])}, seeded {out['seeded']}", flush=True)
    out["env"] = {k: os.environ[k] for k in sorted(_PHASE2_ENV) if k in os.environ}
    return out


def _apply_phase2(plan: dict[str, Any]) -> None:
    import uuid

    import backend.main as M
    from backend import access, accounts, gone_accounts, guard, identity
    from backend.db import ts
    from backend.jobs import store

    for name, text in plan["env"]:
        if text is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = text
    if plan["reset"]:
        # (Work still running on one stops by itself: test_delete_running.)
        for job in store.list_all():
            store.delete(job.id)
        store._truncate_events_for_tests()
    now = time.time()
    tables = {"beta": ("beta_emails",), "users": ("usage", "users")}
    if "users" in plan["clear"]:        # one that was deleted may come again
        accounts._tx(lambda conn: conn.execute(
            "DELETE FROM meta WHERE key LIKE ?", (gone_accounts.PREFIX + "%",)))
        gone_accounts._reset_for_tests()
    for what in plan["clear"]:
        if what == "spend":
            store._truncate_spend_for_tests()
            continue
        for table in tables[what]:
            accounts._tx(lambda conn, t=table: conn.execute(f"DELETE FROM {t}"))
    for u in plan["users"]:
        if u["email"] is not None:
            accounts.set_identity(u["id"], u["email"], u["verified"], now=now)
        else:
            accounts.ensure_user(u["id"])
        for column, ago in (("last_seen_at", u["seen_ago_s"]),
                            ("created_at", u["created_ago_s"])):
            if ago is not None:
                accounts._tx(lambda conn, c=column, at=now - ago: conn.execute(
                    f"UPDATE users SET {c} = ? WHERE id = ?", (ts(at), u["id"])))
    for b in plan["beta"]:
        key = identity.normalize_email(b["email"])
        accounts.beta_upsert([b["email"]], note=b["note"], added_by="svc:stub", now=now)
        if b["added_ago_s"] is not None:
            accounts._tx(lambda conn, at=now - b["added_ago_s"]: conn.execute(
                "UPDATE beta_emails SET added_at = ? WHERE email_norm = ?", (ts(at), key)))
        if b["activated_ago_s"] is not None:
            at = now - b["activated_ago_s"]
            accounts._tx(lambda conn: conn.execute(
                "UPDATE beta_emails SET activated_at = ?, first_seen_at = ?, "
                "last_seen_at = ?, user_id = COALESCE(?, user_id) WHERE email_norm = ?",
                (ts(at), ts(at), ts(at), b["user_id"], key)))
        if b["used_seconds"]:
            grant = accounts.BetaGrant.from_row(accounts.beta_get(key))
            start = grant.month(now)[0]
            accounts._tx(lambda conn: conn.execute(
                "INSERT INTO usage (job_id, user_id, seconds_billed, created_at, "
                "period_start, beta_seconds, grant_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (f"stub_seed_{uuid.uuid4().hex[:12]}", b["user_id"] or "stub_seed",
                 b["used_seconds"], ts(max(now, start)), ts(start), b["used_seconds"],
                 grant.id)))
        if b["removed"]:
            accounts.beta_remove([b["email"]], now=now)
    for s in plan["spend"]:
        store.record_spend({"at": now - s["ago_s"], "owner_id": s["owner_id"],
                            "job_id": None, "stage": s["stage"],
                            "usd_providers": s["usd_providers"],
                            "usd_railway": s["usd_railway"],
                            "usd_modal": s["usd_modal"], "test": s["test"]})
    for f in plan["failures"]:
        job_id, at = uuid.uuid4().hex[:12], now - f["ago_s"]
        render = f["kind"] == "render"
        data = {"code": f["code"], "test": f["test"]}
        if f["kind"] == "analysis":
            data.update(infra=f["ours"], refunded=f["ours"])
        store.record_event(_SEED_FAILURES[f["kind"]], job_id, data, at=at)
        if f["owner_id"]:
            store.record_spend({"at": at, "owner_id": f["owner_id"], "job_id": job_id,
                                "stage": "render" if render else "analyze",
                                "usd_providers": 0.0, "usd_railway": 0.0,
                                "usd_modal": 0.0,
                                "test": f["test"]})
    for module in (access, guard, identity):
        module._reset_for_tests()
    M._SPEND.update(at=float("-inf"), usd=None, error=False, state="open")
    M._STATUS.update(at=float("-inf"), alerts=None)


def phase2_info() -> dict[str, Any]:
    """GET /_test/info's phase 2 block: the switches as they hold now."""
    from backend import access, guard, identity
    return {"access_gate": access.gate(), "cost_guard": guard.mode(),
            "owner_configured": bool(identity.owner_emails())}


def _is_flag(value: Any) -> bool:
    return isinstance(value, bool)


# How the two services may be told to behave (fakes.FakeStripe, FakeMail).
_STRIPE_KNOBS = {
    "down": _is_flag, "offline": _is_flag, "unheard": _is_flag,
    "needs_approval": _is_flag, "card_declined": _is_flag,
    "refund_status": lambda v: v in ("succeeded", "pending", "failed"),
    "refuse": lambda v: isinstance(v, dict) and all(
        type(status) is int for status in v.values())}
_MAIL_KNOBS = {
    "down": _is_flag, "offline": _is_flag, "only_sends": _is_flag,
    "refuse": lambda v: v is None or (
        isinstance(v, list) and [type(x) for x in v] == [int, str])}
_CLERK_KNOBS = {"down": _is_flag, "keeps": _is_flag, "back": _is_flag}


def _check_selling(values: dict) -> dict[str, Any] | None:
    """The "selling" part of a POST /_test/config body, checked, as
    stub_selling.Selling.apply takes it; None without one. Raises
    ConfigError."""
    import stub_selling
    from backend import accounts, auth, billing, contracts, declarations, mailer
    if "selling" not in values:
        return None
    raw = values["selling"]
    names = ("on", "env", "stripe", "mail", "clerk", "customers", "cases")
    if not isinstance(raw, dict) or set(raw) - set(names):
        raise ConfigError(f"selling: an object of {', '.join(names)}")
    on = raw.get("on")
    if on not in (None, True, False, "ready", "sandbox") or type(on) is int:
        raise ConfigError('selling.on: true, "ready", "sandbox" or false')
    if on and not auth.auth_enabled():
        raise ConfigError("selling needs accounts: start the stub with --auth")
    if not on and set(raw) - {"on", "clerk"} and (
            on is False or values.get("reset") or not billing.enabled()):
        raise ConfigError('selling: only with "on": true')
    env: list[tuple[str, str | None]] = []
    for name, value in _object(raw, "env").items():
        if name not in _SELLING_ENV | _SALE_NEEDS or (
                value is not None and name in _SALE_NEEDS):
            raise ConfigError(f"selling.env {name!r}: not a setting the suites "
                              "may set (one the sale needs only to null)")
        for part in str(value or "").split(","):
            if "@" in part:
                _address(part, f"an address in {name}")
        env.append((name, None if value is None else str(value)))
    knobs = {}
    for fake, known in (("stripe", _STRIPE_KNOBS), ("mail", _MAIL_KNOBS),
                        ("clerk", _CLERK_KNOBS)):
        knobs[fake] = _object(raw, fake)
        for name, value in knobs[fake].items():
            if name not in known or not known[name](value):
                raise ConfigError(f"selling.{fake}.{name}: one of "
                                  f"{', '.join(known)}, as the header says")
    if "refuse" in knobs["stripe"]:
        knobs["stripe"]["_refuse"] = knobs["stripe"].pop("refuse")
    customers: list[dict[str, Any]] = []
    for e in _entries(raw, "customers"):
        state, plan = e.get("state"), e.get("plan", "pro")
        c = {"id": _account_id(e.get("id"), "selling.customers[].id"),
             "state": state, "plan": plan, "days": _number(e, "days")}
        if state not in stub_selling.STATES or plan not in accounts.PLAN_ORDER:
            raise ConfigError("selling.customers[]: state one of "
                              f"{', '.join(stub_selling.STATES)}; plan one of "
                              f"{', '.join(accounts.PLAN_ORDER)}")
        if c["days"] is not None and (stub_selling.STATES[state] is None
                                      or c["days"] >= 28):
            raise ConfigError("selling.customers[].days: 0 to 27, for "
                              + ", ".join(k for k, v in stub_selling.STATES.items()
                                          if v is not None))
        if plan not in stub_selling.PLANS_FOR.get(state, accounts.PLAN_ORDER):
            raise ConfigError(f"selling.customers[]: nobody on {plan} can be {state}")
        if (mailer.address(f"{c['id']}@example.com") is None
                or c["id"] in [o["id"] for o in customers]
                or (contracts.orders_of(c["id"]) and not values.get("reset"))):
            raise ConfigError("selling.customers[].id: a new account, the first "
                              "part of an address")
        customers.append(c)
    cases = raw.get("cases") or []
    if cases == "all":
        cases = declarations.NEEDS
    elif not isinstance(cases, list) or any(
            c not in declarations.NEEDS for c in cases):
        raise ConfigError(f'selling.cases: "all" or of {", ".join(declarations.NEEDS)}')
    return {"on": on, "env": env, **knobs, "customers": customers,
            "cases": list(dict.fromkeys(cases))}


def apply_config(values: dict, selling: Any) -> dict[str, Any]:
    """The parts of a POST /_test/config body that hold for the whole
    process: phase 2 (phase2_config) and selling (stub_selling.Selling
    `selling`). Checked whole first (ConfigError: nothing applied); what
    ends comes before what begins."""
    _check_phase2(values)
    sell = _check_selling(values)
    if values.get("reset"):
        selling.reset()
    elif sell is not None and sell["on"] is False:
        selling.switch_off()
    phase2 = phase2_config(values)
    return {"phase2": phase2, "selling": selling.info() if sell is None
            else selling.apply(sell)}


def _start_moto(web_origins: list[str]) -> tuple[Any, str, Any]:
    """A moto S3 server on a free port as the R2 of this stub. CORS as R2
    answers it, by the bucket's rules only: moto's server otherwise
    allows every origin itself (flask-cors), so a fetch() the bucket
    refuses passed here (PR2 live test D2: one that followed a redirect
    into the bucket, Origin: null)."""
    import logging
    # Read when moto.settings is first imported (just below).
    os.environ["MOTO_DISABLE_GLOBAL_CORS"] = "1"

    import boto3
    from moto.server import ThreadedMotoServer
    # moto's werkzeug logs every request; keep the test output readable.
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    srv = ThreadedMotoServer(ip_address="127.0.0.1", port=0, verbose=False)
    srv.start()
    endpoint = f"http://localhost:{srv.get_host_and_port()[1]}"
    env = {"R2_ACCOUNT_ID": "acct0test", "R2_ACCESS_KEY_ID": "AKIATEST",
           "R2_SECRET_ACCESS_KEY": "secret", "R2_BUCKET": "cleocuts-media-test",
           "R2_ENDPOINT_URL": endpoint, "CLEO_MEDIA_BACKEND": "r2",
           "CLEO_UPLOAD_MODE": "multipart"}
    os.environ.update(env)
    s3 = boto3.client("s3", endpoint_url=endpoint, region_name="us-east-1",
                      aws_access_key_id=env["R2_ACCESS_KEY_ID"],
                      aws_secret_access_key=env["R2_SECRET_ACCESS_KEY"])
    s3.create_bucket(Bucket=env["R2_BUCKET"])
    # The bucket as DEPLOY.md §10 sets up the real one (CORS for the web
    # origin, lifecycle rules for abandoned uploads).
    from backend import r2_setup
    s3.put_bucket_cors(Bucket=env["R2_BUCKET"],
                       CORSConfiguration=r2_setup.cors_config(web_origins))
    s3.put_bucket_lifecycle_configuration(Bucket=env["R2_BUCKET"],
                                          LifecycleConfiguration=r2_setup.lifecycle_config())
    return srv, endpoint, s3


def _stub_heavy_modules() -> None:
    """Analysis and the caption burn live in modules the stub never runs."""
    for name in ("src.plugin_api", "plugins.premiere.video_editor_premiere"):
        m = types.ModuleType(name)
        m.__getattr__ = lambda attr: (lambda *a, **k: None)  # type: ignore[attr-defined]
        sys.modules[name] = m


def main() -> None:  # noqa: C901 - one wiring function, read top to bottom
    args = _parse_args()
    tmp = Path(tempfile.mkdtemp(prefix="cleo-stub-"))
    atexit.register(shutil.rmtree, tmp, ignore_errors=True)
    # Playwright stops the stub with SIGTERM, which uvicorn re-raises after
    # its graceful shutdown: leave through SystemExit, so the atexit
    # cleanup (moto, the throwaway database and media) runs.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    _prepare_env(args, tmp)
    web_origins = sorted({args.web_origin, args.web_origin.replace("://localhost", "://127.0.0.1")})
    moto = r2_endpoint = s3 = None
    if args.r2:
        moto, r2_endpoint, s3 = _start_moto(web_origins)
        atexit.register(moto.stop)
    _stub_heavy_modules()

    import backend.main as M
    import backend.pipeline as pipeline
    from backend import captions_v2, errors, exports, llm, media
    from backend import jobs as J
    # Unset is the plan rule here, whatever production is at: the suites
    # that are about the storage rule switch it on (CLEO_STORAGE_RULE).
    J.STORAGE_RULE_DEFAULT = "off"
    from backend.auth import get_owned_job, media_user
    from backend.jobs import store
    from fastapi import Body, Depends, HTTPException, Request
    from fastapi.responses import FileResponse, RedirectResponse
    from fastapi.routing import APIRoute

    stub_media.grid()  # the editor suites need it at once
    speech_built = threading.Event()   # set once the build finished or failed
    speech_state = {"ok": False}

    def _warm_speech() -> None:
        try:
            for o in stub_media.SPEECH_SIZES:
                stub_media.speech(o)
            speech_state["ok"] = True
        except Exception as e:  # no espeak-ng: speech seeds answer 503
            print(f"[stub] speech clip unavailable: {e}", flush=True)
        finally:
            speech_built.set()
    threading.Thread(target=_warm_speech, daemon=True).start()

    def speech_ready(timeout: float) -> bool:
        return speech_built.wait(timeout=timeout) and speech_state["ok"]

    cfg_lock = threading.Lock()
    CFG: dict[str, dict[str, Any]] = {}          # job id → stub behaviour
    CONFIG: dict[str, Any] = {"analysis_seconds": float(os.environ.get("STUB_ANALYSIS_SECONDS") or 6),
                              "by_filename": {}}

    def cfg(job_id: str) -> dict[str, Any]:
        with cfg_lock:
            return dict(CFG.get(job_id) or {})

    def set_cfg(job_id: str, **values: Any) -> None:
        with cfg_lock:
            CFG.setdefault(job_id, {}).update({k: v for k, v in values.items() if v is not None})

    def clip_files(clip: str, orientation: str) -> dict[str, Path]:
        if clip == "speech":
            if not speech_ready(180):
                raise HTTPException(503, "stub: the speech clip is unavailable (espeak-ng?)")
            return stub_media.speech(orientation)
        return stub_media.grid()

    def clip_data(clip: str) -> dict[str, Any]:
        return stub_media.speech_data() if clip == "speech" else stub_media.grid_data()

    # ── previews: real cut, then VP8, cached ──────────────────────────
    real_cuts_preview = pipeline._ffmpeg_cuts_preview
    preview_cache = tmp / "preview-cache"
    preview_cache.mkdir()

    def _content_id(path: str) -> str:
        h = hashlib.sha1()
        with open(path, "rb") as fh:
            h.update(fh.read(1 << 16))
        return f"{os.path.getsize(path)}-{h.hexdigest()}"

    def chromium_cuts_preview(input_path: str, segments, output_path: str,
                              effects=None) -> None:
        segs = [[round(float(s), 3), round(float(e), 3)] for s, e in segments]
        key = hashlib.sha1(f"{_content_id(input_path)}{segs}{effects}".encode()).hexdigest()
        cached = preview_cache / f"{key}.webm"
        if not cached.exists():
            h264 = preview_cache / f"{key}.{threading.get_ident()}.mp4"
            try:
                real_cuts_preview(input_path, segments, str(h264), effects)
                stub_media.webm(h264, preview_cache / f"{key}.{threading.get_ident()}.webm")
                os.replace(preview_cache / f"{key}.{threading.get_ident()}.webm", cached)
            finally:
                h264.unlink(missing_ok=True)
        shutil.copyfile(cached, output_path)

    pipeline._ffmpeg_cuts_preview = chromium_cuts_preview

    # ── the header probe of an upload in R2: random bytes stay unknown ─
    # The R2 suites upload random bytes as videos (_prepare_env). Now and
    # then ffprobe takes such bytes for a stream of their own (a picture
    # stream without sound, an LRC subtitle, an audio stream: about one
    # 3 MiB payload in 200 here), and POST /jobs refused that "video"
    # (no_audio, no_video, video_too_short) at random: a suite that goes on
    # to Let's go failed once in a while. An object without a container
    # signature (stub_server.has_container_signature) is probed as unknown,
    # like the random bytes ffprobe can't read at all (accepted, as the
    # backend accepts a video whose header says nothing); the stub's clips
    # and its refusal clips (audio.m4a, silent.mp4, short.mp4) are probed
    # for real.
    real_probe_remote = M._probe_remote

    def stub_probe_remote(url: str):
        import urllib.request
        try:
            req = urllib.request.Request(url, headers={"Range": "bytes=0-15"})
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(req, timeout=10) as r:
                head = r.read(16)
        except Exception:
            return real_probe_remote(url)
        if not has_container_signature(head):
            return M._Probed((None, None, None))
        return real_probe_remote(url)

    M._probe_remote = stub_probe_remote

    # ── span transcription (backlog #20): no ffmpeg cut, no Groq ──────
    # Seed option `span`: {text: "words to find" (spread over the span;
    # default none: Whisper heard nothing), fail: n (the first n calls
    # fail, 502), seconds: s (each call takes that long)}.
    import re as _re
    from backend import span_transcribe
    span_fails: dict[str, int] = {}

    def fake_span(source: str, span: dict, language, duration, listener=None):
        m = _re.search(r"jobs/([0-9a-f]{12})/", source)
        job_id = m.group(1) if m else ""
        opt = cfg(job_id).get("span") or {}
        if opt.get("seconds"):
            time.sleep(float(opt["seconds"]))
        with cfg_lock:
            used = span_fails.get(job_id, 0)
            span_fails[job_id] = used + 1
        if used < int(opt.get("fail") or 0):
            raise span_transcribe.SpanError(502, "transcription_unavailable")
        toks = str(opt.get("text") or "").split()
        a, b = float(span["start"]), float(span["end"])
        d = (b - a) / max(1, len(toks))
        return ([{"word": t, "start": a + i * d + 0.02, "end": a + (i + 1) * d - 0.02,
                  "probability": 0.9} for i, t in enumerate(toks)], 0.0)

    span_transcribe.transcribe = fake_span

    # ── filmstrips (UX7b): the real sprite of the clip's proxy, cached ─
    fs_lock = threading.Lock()

    def filmstrip_of(proxy: Path, out_dir: Path) -> dict[str, Any] | None:
        cached = preview_cache / f"fs-{_content_id(str(proxy))}.jpg"
        meta_file = cached.with_suffix(".json")
        with fs_lock:
            if not meta_file.exists():
                meta = pipeline.make_filmstrip(str(proxy), str(cached))
                if not meta:
                    return None
                meta_file.write_text(json.dumps(meta))
        shutil.copyfile(cached, out_dir / pipeline.FILMSTRIP_NAME)
        return json.loads(meta_file.read_text())

    from backend import cut_kinds
    from backend import doc as edit_doc

    def clip_doc(clip: str, data: dict[str, Any], settings: dict | None,
                 extra_words: list | None = None, fillers: list | None = None,
                 whisper_times: bool = False) -> dict[str, Any]:
        """The edit document of a stub clip, as the analysis builds it."""
        if clip == "speech":
            spoken = stub_media.speech_words()
            if whisper_times:
                spoken = stub_media.whisper_like(spoken)
            raw = spoken + [dict(w) for w in extra_words or ()]
            words = edit_doc.words_from_transcript(raw, fillers)
        else:
            words = edit_doc.words_from_units(data["subtitles"])
        return edit_doc.build_doc(words, data["language"], settings or {},
                                  segments=data["segments"])

    peaks_cache: dict[str, bytes | None] = {}

    def clip_peaks(src: Path | str, out_dir: Path) -> str | None:
        """peaks.bin of a stub clip (the real audio_analysis, once per
        clip file), so the editor snaps text-cut edges as in production."""
        from backend import audio_analysis
        key = str(src)
        if key not in peaks_cache:
            try:
                peaks_cache[key] = audio_analysis.compute_peaks(key, timeout=60)
            except Exception as e:  # noqa: BLE001 — the stub runs without peaks then
                print(f"[stub] no peaks for {key}: {e}", flush=True)
                peaks_cache[key] = None
        blob = peaks_cache[key]
        if not blob:
            return None
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / "peaks.bin"
        path.write_bytes(blob)
        return str(path)

    def analysis_result(clip: str, orientation: str, out_dir: Path,
                        audio_warnings: list[str] | None = None,
                        settings: dict | None = None,
                        ai_cuts: list | None = None,
                        extra_words: list | None = None,
                        filmstrip: bool = True,
                        whisper_times: bool = False,
                        first_preview: bool = True,
                        language: str | None = None) -> dict[str, Any]:
        """What pipeline.analyze_only returns, for a stub clip, with its
        files (normalized, proxy, first preview) in `out_dir`. Every cut
        range gets its kind (backend/cut_kinds.py, UX10) from the
        analysis log and the doc's filler words, and the cut words theirs;
        `ai_cuts` / `extra_words` / `language`: see the seed options; `first_preview`
        False: no first preview, as analysed with CLEO_PROXY_VIDEO=direct
        (pipeline.first_preview_wanted)."""
        files = clip_files(clip, orientation)
        data = dict(clip_data(clip))
        if language:
            data["language"] = language
        log: list = []
        fillers: list = []
        for cs, ce, kind in ai_cuts or ():
            vs, ve = float(cs), float(ce)
            kept = []
            for s0, e0 in data["segments"]:
                if e0 <= vs or s0 >= ve:
                    kept.append([s0, e0])
                    continue
                if s0 < vs:
                    kept.append([s0, vs])
                if e0 > ve:
                    kept.append([ve, e0])
            data["segments"] = kept
            data["cut_ranges"] = pipeline._invert_segments([tuple(x) for x in kept], data["duration"])
            log.append((kind, vs, ve))
            if kind == "filler":
                fillers.append({"start": vs, "end": ve, "word": "repeat"})
        out_dir.mkdir(parents=True, exist_ok=True)
        norm = out_dir / "normalized.mp4"
        media._link_or_copy(files["src"], norm)
        media._link_or_copy(files["proxy"], out_dir / pipeline.PROXY_NAME)
        preview = out_dir / "preview.mp4"
        if first_preview:
            chromium_cuts_preview(str(files["proxy"]), data["segments"], str(preview))
        poster = out_dir / pipeline.POSTER_NAME
        segs = data["segments"]
        poster_ok = pipeline.make_poster(str(files["proxy"]), float(segs[0][0]) if segs else 0.0,
                                         str(poster))
        doc = clip_doc(clip, data, settings, extra_words, fillers, whisper_times)
        peaks = clip_peaks(files["src"], out_dir)
        cuts = cut_kinds.label(data["cut_ranges"], log=log, words=doc["words"])
        cut_kinds.mark_words(doc["words"], cuts)
        fs_meta = filmstrip_of(files["proxy"], out_dir) if filmstrip else None
        return {"filmstrip_meta": fs_meta,
                "filmstrip_path": str(out_dir / pipeline.FILMSTRIP_NAME) if fs_meta else None,
                "normalized_path": str(norm),
                "preview_path": str(preview) if first_preview else None,
                "poster_path": str(poster) if poster_ok else None,
                "segments": [tuple(s) for s in data["segments"]], "subtitles": data["subtitles"],
                "duration": data["duration"],
                "cut_ranges": cuts,
                "language": data["language"], "audio_warnings": audio_warnings or [],
                "audio_levels": {}, "scene_events": [],
                "doc": doc, "peaks_path": peaks,
                # A phone's 1080p frame (the stub clips are smaller): the
                # export offers 720p and 1080p, as for a real upload.
                **clip_sizes(orientation)}

    def clip_sizes(orientation: str) -> dict[str, list[int]]:
        size = [1920, 1080] if orientation == "landscape" else [1080, 1920]
        return {"source_size": list(size), "video_size": list(size)}

    def review_fields(res: dict[str, Any], stored: dict[str, Any]) -> dict[str, Any]:
        """The job fields _run_analyze_inner commits for a finished analysis."""
        return dict(status="awaiting_review", message="Review subtitles", progress=100.0,
                    segments=res["segments"],
                    **pipeline.first_preview_fields(res["segments"], stored),
                    subtitles=res["subtitles"], duration=res["duration"],
                    cut_ranges=res["cut_ranges"], language=res["language"],
                    audio_warnings=res["audio_warnings"], audio_levels=res["audio_levels"],
                    scene_events=res["scene_events"], doc=res.get("doc"), doc_rev=0,
                    # both stub clips are 30 fps CFR, like a new job's mezz (UT3)
                    mezz_fps=30.0, mezz_cfr=True,
                    source_size=res.get("source_size"), video_size=res.get("video_size"))

    # ── fake analysis (the real worker around it) ─────────────────────
    def source_is_wide(path: str) -> bool:
        """The upload's picture is wider than high (False when ffprobe
        can't tell: random bytes, an audio file)."""
        import subprocess
        from src.ffmpeg_utils import get_ffprobe_path
        try:
            r = subprocess.run([get_ffprobe_path(), "-v", "error", "-select_streams", "v:0",
                                "-show_entries", "stream=width,height", "-of", "json", path],
                               capture_output=True, text=True, timeout=20)
            st = (json.loads(r.stdout or "{}").get("streams") or [{}])[0]
            return int(st.get("width") or 0) > int(st.get("height") or 0)
        except Exception:  # noqa: BLE001 — portrait then, as before
            return False

    def fake_analyze_only(input_path: str, output_dir: str, settings: dict,
                          progress_cb, on_normalized=None, **_: Any) -> dict[str, Any]:
        job_id = Path(output_dir).name
        job = store.get(job_id)
        s = settings or {}
        # (Read before on_normalized: the worker drops the upload then.)
        wide_source = s.get("target_aspect") == "original" and source_is_wide(input_path)
        per_file = dict(CONFIG["by_filename"].get(job.filename if job else "", {}))
        total = float(per_file.pop("analysis_seconds", CONFIG["analysis_seconds"]))
        weight = sum(dt for *_, dt in STAGES)
        for code, msg, pct, dt in STAGES:
            progress_cb(errors.stage_message(code, msg), float(pct))
            time.sleep(total * dt / weight)
        if on_normalized is not None:
            on_normalized()
        landscape = (s.get("target_aspect") == "16:9"
                     or ("target_aspect" not in s and s.get("smartcam_format") == "landscape")
                     # "Original" keeps the source's frame, as the real
                     # analysis does: a landscape upload stays landscape.
                     or wide_source)
        clip = per_file.pop("clip", None) or ("speech" if speech_ready(120) else "grid")
        orientation = "landscape" if landscape else "portrait"
        # As the analysis does: no first preview for a job whose editor
        # plays the proxy (pipeline.first_preview_wanted) — built on demand when a
        # player falls back. Made as before for the proxy modes of a
        # backend without proxy playback (off, probe, probe-none), or
        # when the file's config says first_preview: true.
        first_preview = per_file.pop("first_preview",
                                     per_file.get("proxy", "on") not in ("on", "real"))
        set_cfg(job_id, **{"proxy": "on", "render": "ok", "clip": clip,
                           "orientation": orientation, **per_file})
        return analysis_result(clip, orientation, Path(output_dir), settings=settings,
                               first_preview=first_preview is not False)

    M.analyze_only = fake_analyze_only

    # ── fake render ───────────────────────────────────────────────────
    def fake_render_to_keys(*, job_id: str, out_prefix: str, store: str, segments=None,
                            settings=None, progress_cb=None, **_: Any) -> dict[str, Any]:
        c = cfg(job_id)
        secs = float(c.get("render_seconds", 2.0))
        n = max(1, len(segments or []))
        for pct in (10, 40, 70, 90):
            if progress_cb:
                progress_cb(errors.stage_message("render.encode", f"Rendering {n} clip(s)…", n=n)
                            if pct < 90 else errors.stage_message("render.finish", "Finishing…"),
                            float(pct))
            time.sleep(secs / 4)
        if c.get("render") == "fail":
            raise RuntimeError("Render worker unavailable (modal_unavailable)")
        if c.get("render") == "characters":
            raise captions_v2.CaptionCharactersError("1 caption: 4 characters no font has", STUB_WORD)
        files = clip_files(c.get("clip", "grid"), c.get("orientation", "portrait"))
        formats = ["primary"] + [f for f in (settings or {}).get("output_formats") or []
                                 if f in pipeline.EXPORT_FORMATS]
        outputs = {}
        for fmt in formats:
            key = f"{out_prefix}{'primary' if fmt == 'primary' else fmt.replace(':', 'x')}.mp4"
            outputs[fmt] = {"key": key, "size": media.put_file(files["proxy"], key,
                                                               content_type="video/mp4", store=store)}
        tkey = f"{out_prefix}thumb.jpg"
        tsize = media.put_file(files["thumb"], tkey, content_type="image/jpeg", store=store)
        return {"outputs": outputs, "thumb": {"key": tkey, "size": tsize}, "hooks": []}

    pipeline.render_to_keys = fake_render_to_keys
    llm.generate_social_caption = lambda *a, **k: dict(SOCIAL)

    # ── per-job behaviour: slow rebuilds, has_proxy, proxy-video ──────
    real_rebuild = M._rebuild_preview

    def slow_rebuild(job_id: str, source, segments, effects=None) -> None:
        delay = float(cfg(job_id).get("slow_rebuild") or 0)
        if delay:
            time.sleep(delay)
        return real_rebuild(job_id, source, segments, effects)

    M._rebuild_preview = slow_rebuild

    real_has_proxy = J.Job._has_proxy

    def has_proxy(self) -> bool:
        # What the editor plays decides whether saves rebuild the server
        # preview (main._preview_needed): the seed's proxy mode.
        mode = cfg(self.id).get("proxy")
        if mode in ("off", "probe-none"):
            return False
        if mode in ("on", "probe"):
            return True
        return real_has_proxy(self)

    J.Job._has_proxy = has_proxy
    real_to_dict = J.Job.to_dict

    def to_dict(self, **kw: Any) -> dict[str, Any]:
        d = real_to_dict(self, **kw)
        mode = cfg(self.id).get("proxy")
        if mode == "on":
            d["has_proxy"] = True
        elif mode == "off":
            d["has_proxy"] = False
        elif mode in ("probe", "probe-none"):
            d.pop("has_proxy", None)   # a backend from before the proxy
        if cfg(self.id).get("fps"):
            d["fps"] = cfg(self.id)["fps"]
            d.pop("proxy_fps", None)
            if cfg(self.id).get("proxy_fps"):
                d["proxy_fps"] = cfg(self.id)["proxy_fps"]
        return d

    J.Job.to_dict = to_dict
    real_proxy_video = M.proxy_video

    def proxy_video(job_id: str, user=Depends(media_user)):
        if cfg(job_id).get("proxy") in ("off", "probe-none"):
            get_owned_job(job_id, user)
            raise HTTPException(404, "proxy_not_ready")
        return real_proxy_video(job_id, user)

    # First, so it wins over the backend's own route.
    M.app.router.routes.insert(0, APIRoute("/jobs/{job_id}/proxy-video", proxy_video,
                                           methods=["GET"]))
    real_peaks = M.job_peaks

    def job_peaks(job_id: str, request: Request, user=Depends(media_user)):
        """peaks "redirect": what the route did for R2 jobs before UX10's
        fix: a 307 to another origin (localhost / 127.0.0.1 swapped here,
        the presigned R2 URL there), which a cross-origin fetch can't read."""
        if cfg(job_id).get("peaks") == "redirect":
            get_owned_job(job_id, user)
            u = request.url
            host = "127.0.0.1" if u.hostname == "localhost" else "localhost"
            return RedirectResponse(str(u.replace(hostname=host)), status_code=307)
        return real_peaks(job_id, user)

    # real classes (this module's annotations are strings, Request is local)
    job_peaks.__annotations__ = {"job_id": str, "request": Request}

    M.app.router.routes.insert(0, APIRoute("/jobs/{job_id}/peaks", job_peaks, methods=["GET"]))

    # ── seeds ─────────────────────────────────────────────────────────
    def create(opts: dict[str, Any], settings: dict, filename: str,
               preset: tuple[str | None, str | None]) -> Any:
        job = store.create(None, dict(opts.get("settings") or settings),
                           filename=opts.get("filename") or filename,
                           owner_id=opts.get("owner") or None,
                           preset_id=opts.get("preset_id", preset[0]),
                           preset_label=opts.get("preset_label", preset[1]))
        if opts.get("caption_preset"):
            store.update(job.id, settings={**job.settings, "caption_preset": opts["caption_preset"]})
        if opts.get("format_warning"):
            store.update(job.id, format_warning=opts["format_warning"])
        return job

    def seed_review(job, clip: str, orientation: str, warnings: list[str] | None = None,
                    with_doc: bool = True, with_poster: bool = True,
                    ai_cuts: list | None = None,
                    extra_words: list | None = None, filmstrip: bool = True,
                    whisper_times: bool = False, first_preview: bool = True,
                    language: str | None = None) -> None:
        where = media.backend()
        ws = M._workspace(job.id, "seed")
        try:
            res = analysis_result(clip, orientation, ws, warnings, settings=job.settings,
                                  ai_cuts=ai_cuts, extra_words=extra_words,
                                  filmstrip=filmstrip, whisper_times=whisper_times,
                                  first_preview=first_preview, language=language)
            if not with_doc:
                res["doc"] = None
            if not with_poster:
                res["poster_path"] = None
            stored = M._store_analysis(job.id, res, lambda *_a: None, where)
        finally:
            shutil.rmtree(M._workspace(job.id), ignore_errors=True)
        store.update(job.id, **review_fields(res, stored), **stored,
                     analysis_segments_hash=exports.segments_hash(res["segments"]))

    def put_render(job_id: str, prefix: str, clip: str, orientation: str
                   ) -> tuple[dict[str, str], dict[str, int], str]:
        """The stub clip stored as a render under `prefix`: (output_keys,
        sizes, thumb key)."""
        where = media.backend()
        files = clip_files(clip, orientation)
        output_keys, sizes = {}, {}
        fmts = ["primary"] + list((store.get(job_id).settings or {}).get("output_formats") or [])
        for fmt in fmts:
            key = f"{prefix}{'primary' if fmt == 'primary' else fmt.replace(':', 'x')}.mp4"
            sizes[key] = media.put_file(files["proxy"], key, content_type="video/mp4", store=where)
            output_keys[fmt] = key
        tkey = f"{prefix}thumb.jpg"
        sizes[tkey] = media.put_file(files["thumb"], tkey, content_type="image/jpeg", store=where)
        return output_keys, sizes, tkey

    def seed_spec(job_id: str, clip: str, orientation: str) -> None:
        """A finished speculative render (UX11) of the job as it is now,
        like backend.main._run_spec leaves it (engine not pinned here:
        the stub's renders stay v1)."""
        cur = store.get(job_id)
        gen = int(cur.render_gen or 0) + 1
        keys, sizes, tkey = put_render(job_id, f"{media.job_prefix(job_id)}r{gen}/",
                                       clip, orientation)
        units = exports.analysis_units(cur)
        store.update(job_id, render_gen=gen, spec={
            "gen": gen, "status": "done", "at": time.time(), "done_at": time.time(),
            "state": exports.state_fingerprint(cur, captions_v2.style_for(cur)),
            "units": exports.spec_unit_digests(cur, units), "pinned": False,
            "output_keys": keys, "media_bytes": sizes, "thumb_key": tkey,
            "hook_clips": [], "export_captions": exports.export_captions(units, cur)})

    def seed_done(job, clip: str, orientation: str, hooks: bool) -> None:
        seed_review(job, clip, orientation)
        where = media.backend()
        files = clip_files(clip, orientation)
        prefix = f"{media.job_prefix(job.id)}r1/"
        output_keys, sizes = {}, {}
        fmts = ["primary"] + list((store.get(job.id).settings or {}).get("output_formats") or [])
        for fmt in fmts:
            key = f"{prefix}{'primary' if fmt == 'primary' else fmt.replace(':', 'x')}.mp4"
            sizes[key] = media.put_file(files["proxy"], key, content_type="video/mp4", store=where)
            output_keys[fmt] = key
        hook_clips = []
        if hooks:
            for h in HOOKS:
                key = f"{prefix}{h['key']}.mp4"
                sizes[key] = media.put_file(files["proxy"], key, content_type="video/mp4", store=where)
                output_keys[h["key"]] = key
                hook_clips.append(dict(h))
        tkey = f"{prefix}thumb.jpg"
        sizes[tkey] = media.put_file(files["thumb"], tkey, content_type="image/jpeg", store=where)
        cur = store.get(job.id)
        store.update(job.id, status="done", message="Done", progress=100.0, render_gen=1,
                     output_keys=output_keys, thumb_key=tkey, hook_clips=hook_clips,
                     media_bytes={**(cur.media_bytes or {}), **sizes}, renders_ok=1,
                     export_captions=exports.export_captions(
                         exports.analysis_units(cur), cur),
                     social_caption=SOCIAL["caption"] if hooks else "",
                     social_hashtags=list(SOCIAL["hashtags"]) if hooks else [])

    def long_words(n: int, duration: float) -> list[dict[str, Any]]:
        """n doc words over the clip (a 30-minute podcast's word count
        squeezed into the stub clip, so PATCH accepts their times):
        the speech script's words in a loop, 12-word sentences."""
        vocab = [w["text"].strip(".,:") for w in stub_media.speech_words()] or ["word"]
        step = max(duration - 0.5, 1.0) / n
        out = []
        for i in range(n):
            text = vocab[i % len(vocab)]
            if i % 12 == 11:
                text += "."
            t0 = round(i * step, 3)
            out.append({"id": f"w{i + 1:05d}", "text": text, "start": t0,
                        "end": round(t0 + step * 0.9, 3)})
        return out

    def seed(name: str, opts: dict[str, Any]) -> dict[str, Any]:
        clip = opts.get("clip")
        orientation = opts.get("orientation") or "portrait"
        tiktok = ("tiktok", "TikTok / Reels")
        fs = opts.get("filmstrip", True) is not False
        fp = opts.get("first_preview", True) is not False
        if name == "review":
            clip = clip or "grid"
            job = create(opts, {"caption_preset": "clipper"}, "test.mp4", (None, None))
            seed_review(job, clip, orientation, with_doc=opts.get("doc", True) is not False,
                        filmstrip=fs, first_preview=fp)
            proxy = "off"
        elif name in ("review_speech", "render_failed"):
            clip = clip or "speech"
            job = create(opts, TIKTOK, "tiktok_3_mistakes.mp4" if name == "review_speech"
                         else "interview_cut_final.mp4", tiktok)
            seed_review(job, clip, orientation, opts.get("warnings"),
                        with_doc=opts.get("doc", True) is not False,
                        with_poster=opts.get("poster", True) is not False,
                        ai_cuts=opts.get("ai_cuts"), extra_words=opts.get("extra_words"),
                        filmstrip=fs, whisper_times=opts.get("whisper_times") is True,
                        first_preview=fp, language=opts.get("language"))
            if name == "render_failed":
                store.update(job.id, message="render_failed",
                             error="Render worker unavailable (modal_unavailable)",
                             error_code="render_unavailable")
            proxy = "on"
        elif name == "review_long":
            clip = clip or "speech"
            job = create(opts, TIKTOK, "podcast_ep30_full.mp4", tiktok)
            seed_review(job, clip, orientation, filmstrip=fs, first_preview=fp)
            cur = store.get(job.id)
            words = long_words(int(opts.get("words") or 10_000), float(cur.duration or 30.0))
            store.update(job.id, doc={**cur.doc, "words": words}, doc_rev=0)
            proxy = "on"
        elif name == "review_land":
            clip, orientation = clip or "speech", "landscape"
            job = create(opts, PODCAST, "podcast_ep12_clip.mp4", ("podcast", "Podcast"))
            seed_review(job, clip, orientation, ["audio_quiet"], filmstrip=fs,
                        first_preview=fp)
            proxy = "on"
        elif name in ("analyzing", "queued", "rendering", "error", "err_no_speech",
                      "err_unreadable"):
            clip = clip or "speech"
            fields = {
                "analyzing": dict(status="processing", progress=62.0, **errors.stage(
                    "analyze.transcribe") | {"message": "Transcribing (62%)…"}),
                "queued": dict(status="processing", progress=0.0, queue_position=3,
                               **errors.stage("queued")),
                "rendering": dict(status="processing", progress=58.0, segments=[[0.0, 5.0]],
                                  **errors.stage("render.encode", n=6)
                                  | {"message": "Rendering 6 clip(s) on Modal…"}),
                "error": dict(status="error", progress=0.0,
                              error="No speech detected in the video.",
                              **errors.job_error("no_speech")),
                # §1.7 row 1: music only, minutes back.
                "err_no_speech": dict(status="error", progress=0.0, refunded=True,
                                      error="No speech detected in the video.",
                                      **errors.job_error("no_speech")),
                # §1.7 row 5: ffmpeg couldn't decode the upload.
                "err_unreadable": dict(status="error", progress=0.0, refunded=True,
                                       error="ffmpeg normalize failed: Invalid data found "
                                             "when processing input (/tmp/x/source.mov)",
                                       **errors.job_error("unreadable_video")),
            }[name]
            names = {"analyzing": "day_in_berlin_vlog.mp4", "queued": "q_and_a_livestream.mp4",
                     "rendering": "product_demo_v2.mp4", "error": "screen_recording_no_mic.mov",
                     "err_no_speech": "lofi_beats_no_voice.mp4",
                     "err_unreadable": "prores_4444_master.mov"}
            job = create(opts, PODCAST if name == "queued" else TIKTOK, names[name],
                         ("podcast", "Podcast") if name == "queued" else tiktok)
            store.update(job.id, **fields)
            proxy = "on"
        elif name in ("done", "done_land"):
            land = name == "done_land"
            clip = clip or "speech"
            orientation = "landscape" if land else orientation
            job = create(opts, PODCAST if land else TIKTOK,
                         "podcast_ep11_highlight.mp4" if land else "tiktok_3_mistakes_final.mp4",
                         ("podcast", "Podcast") if land else tiktok)
            seed_done(job, clip, orientation, hooks=not land)
            proxy = "on"
        elif name == "edited":
            # Exported once, then back in review (UX11's reopen): Projects
            # shows "Edited since export".
            clip = clip or "speech"
            job = create(opts, TIKTOK, "tiktok_3_mistakes_v2.mp4", tiktok)
            seed_done(job, clip, orientation, hooks=False)
            store.update(job.id, status="awaiting_review", message="Review subtitles")
            proxy = "on"
        elif name == "projects_all_expired":
            # Deleted after its retention: the id is all a browser keeps.
            job = create(opts, TIKTOK, "first_test_video.mp4", tiktok)
            store.delete(job.id)
            print(f"[stub] seeded {name} {job.id} (deleted)", flush=True)
            return {"id": job.id, "seed": name, "filename": job.filename, "status": "deleted"}
        else:
            raise HTTPException(404, f"unknown seed {name!r}; seeds: {', '.join(SEED_NAMES)}")
        if opts.get("age_s"):
            store.update(job.id, created_at=time.time() - float(opts["age_s"]))
        if opts.get("renders_ok") is not None:
            store.update(job.id, renders_ok=int(opts["renders_ok"]))
        if opts.get("exported_ago_s") is not None:
            store.update(job.id, exported_at=time.time() - float(opts["exported_ago_s"]))
        if opts.get("video") is False:
            store.update(job.id, output_keys={})
        if opts.get("doc_version") is not None and store.get(job.id).doc:
            # a project from before doc version 3 (the shipped presets' old rules)
            cur = store.get(job.id)
            store.update(job.id, doc={**cur.doc, "v": int(opts["doc_version"])})
        if opts.get("texts") and store.get(job.id).doc:
            cur = store.get(job.id)
            words = [dict(w) for w in cur.doc["words"]]
            for i, text in opts["texts"].items():
                words[int(i)]["text"] = str(text)
            store.update(job.id, doc={**cur.doc, "words": words})
        if "video_size" in opts:
            # [w, h] of the mezz (the export's quality ceiling); null: a
            # job analysed before it was recorded.
            size = opts["video_size"]
            store.update(job.id, video_size=list(size) if size else None,
                         source_size=list(size) if size else None)
        if opts.get("fps") and opts.get("proxy_fps"):
            store.update(job.id, mezz_fps=float(opts["fps"]),
                         **({"proxy_fps": float(opts["proxy_fps"])}
                            if hasattr(J.Job, "proxy_fps") else {}))
        if opts.get("spec") == "ready" and store.get(job.id).status == "awaiting_review":
            seed_spec(job.id, clip or "grid", orientation)
        set_cfg(job.id, proxy=opts.get("proxy") or proxy, render=opts.get("render") or "ok",
                fps=opts.get("fps"), proxy_fps=opts.get("proxy_fps"),
                peaks=opts.get("peaks"), span=opts.get("span"),
                render_seconds=opts.get("render_seconds"), slow_rebuild=opts.get("slow_rebuild"),
                clip=clip or "grid", orientation=orientation)
        if opts.get("sweep") is True:
            M.sweep_storage()
        j = store.get(job.id)
        if j is None:
            print(f"[stub] seeded {name} {job.id} (gone with the sweep)", flush=True)
            return {"id": job.id, "seed": name, "filename": job.filename, "status": "deleted"}
        print(f"[stub] seeded {name} {job.id} ({cfg(job.id)})", flush=True)
        return {"id": job.id, "seed": name, "filename": j.filename, "status": j.status,
                "stub": cfg(job.id)}

    # ── test API ──────────────────────────────────────────────────────
    app = M.app
    import stub_selling
    selling = stub_selling.Selling(args.web_origin, f"http://localhost:{args.port}")
    selling.routes(app)

    @app.post("/_test/seed/{name}")
    def _test_seed(name: str, opts: dict = Body(default={})):
        return seed(name, opts or {})

    @app.post("/_test/config")
    def _test_config(values: dict = Body(default={})):
        values = values or {}
        try:
            whole = apply_config(values, selling)   # checked first: nothing on a 400
        except ConfigError as e:
            raise HTTPException(400, f"stub: {e}")
        if "analysis_seconds" in values:
            CONFIG["analysis_seconds"] = float(values["analysis_seconds"])
        for fname, v in (values.get("by_filename") or {}).items():
            CONFIG["by_filename"][fname] = dict(v or {})
        return {**CONFIG, **whole}

    @app.get("/_test/job/{job_id}")
    def _test_job(job_id: str):
        j = store.get(job_id)
        if j is None:
            raise HTTPException(404, "job not found")
        where = media.store_of(j)
        size = None
        if j.source_key:
            try:
                size = media.size(j.source_key, store=where)
            except Exception:
                size = None
        return {**j.to_dict(), "source_key": j.source_key, "owner_id": j.owner_id,
                "mezz_key": j.mezz_key, "proxy_key": j.proxy_key, "preview_key": j.preview_key,
                "output_keys": j.output_keys, "media_store": where, "size": size,
                "settings": {k: v for k, v in (j.settings or {}).items() if not k.startswith("_")},
                "stub": cfg(job_id)}

    @app.get("/_test/media/{name}")
    def _test_media(name: str):
        if name == "grid.mp4":
            return FileResponse(stub_media.grid()["src"], media_type="video/mp4")
        if name in ("speech.mp4", "speech_land.mp4"):
            files = clip_files("speech", "landscape" if name == "speech_land.mp4" else "portrait")
            return FileResponse(files["src"], media_type="video/mp4")
        if name == "long.webm":
            return FileResponse(stub_media.long_video(), media_type="video/webm")
        if name in stub_media.FRAME_MEDIA:
            return FileResponse(stub_media.frame_media(name), media_type="video/webm")
        if name in stub_media.REFUSED_MEDIA:
            return FileResponse(stub_media.refused_media(name),
                                media_type={"m4a": "audio/mp4", "webm": "video/webm"}.get(
                                    name.rsplit(".", 1)[-1], "video/mp4"))
        raise HTTPException(404, "unknown media")

    @app.get("/_test/info")
    def _test_info():
        return {"auth_test": args.auth, "r2": args.r2, "r2_endpoint": r2_endpoint,
                "web_origins": web_origins, "speech": speech_state["ok"], "seeds": SEED_NAMES,
                "phase2": phase2_info(), "selling": selling.info()}

    if args.r2:
        @app.get("/_test/uploads")
        def _test_uploads():
            bucket = os.environ["R2_BUCKET"]
            ups = s3.list_multipart_uploads(Bucket=bucket).get("Uploads") or []
            objs = s3.list_objects_v2(Bucket=bucket, Prefix="uploads/").get("Contents") or []
            return {"open": [u["Key"] for u in ups], "objects": {o["Key"]: o["Size"] for o in objs}}

    print(f"[stub] backend on http://{args.host}:{args.port} (auth_test={args.auth}, "
          f"r2={r2_endpoint or 'off'}, cors={os.environ['CLEO_ALLOWED_ORIGINS']}, tmp={tmp})",
          flush=True)
    import uvicorn
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
