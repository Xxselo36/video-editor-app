"""A project as the analysis and an export leave it, with a stored file of
every kind there is (tests of the storage rule: test_storage_dates.py,
test_storage_sweep.py). The files hold letters, their sizes tell them
apart."""
from __future__ import annotations

from pathlib import Path

import backend.main as M
from backend import media, storage
from backend.jobs import store

FONT = "noto-sans-jp-800"
# What only editing needs: the recording and the working files (bytes) …
EDIT_FILES = {
    "mezz.mp4": 1000, "proxy.mp4": 200, "preview/v1.mp4": 300,
    "peaks.bin": 40, "poster.jpg": 50, "filmstrip.jpg": 60,
    f"fonts/{FONT}.0123abcd.woff2": 7, f"fonts/{FONT}.0123abcd.ttf": 8,
    f"fonts/{FONT}.0123abcd.json": 9}
EDIT_BYTES = sum(EDIT_FILES.values())
# … and an export: the formats, a bonus clip, the picture.
EXPORT_FILES = {"primary.mp4": 500, "1x1.mp4": 400, "hook_1.mp4": 100,
                "thumb.jpg": 30}
EXPORT_BYTES = sum(EXPORT_FILES.values())

UNITS = [{"start": 0.2, "end": 0.6, "text": "Hallo"},
         {"start": 0.6, "end": 1.0, "text": "Welt."},
         {"start": 5.5, "end": 6.0, "text": "Ende"}]
# A word of the recording the cut leaves out: only editing knows it (and
# the captions an older editor sent for the export).
SECRET = "geheim"
SENT = [*UNITS[:2], {"start": 4.2, "end": 4.6, "text": SECRET}, UNITS[2]]
WORDS = [{"id": "w0001", "text": "Hallo", "start": 0.2, "end": 0.6},
         {"id": "w0002", "text": "Welt.", "start": 0.6, "end": 1.0},
         {"id": "w0003", "text": SECRET, "start": 4.2, "end": 4.6},
         {"id": "w0004", "text": "Ende", "start": 5.5, "end": 6.0}]
FILMSTRIP = {"n": 10, "interval": 1.0, "tileW": 160, "tileH": 90}


def put(job_id: str, files: dict[str, int], where: str,
        folder: str = "") -> dict[str, int]:
    """Store `files` (name: size) under jobs/{id}/{folder}; {key: size}."""
    out = {}
    src = Path(M._TMP_ROOT) / "storage-project.bin"
    src.parent.mkdir(parents=True, exist_ok=True)
    for name, size in files.items():
        key = f"jobs/{job_id}/{folder}{name}"
        src.write_bytes(name[-1:].encode() * size)
        assert media.put_file(src, key, content_type="video/mp4",
                              store=where) == size
        src.unlink()    # (a stored local file may be a link to it)
        out[key] = size
    return out


def analysed(owner: str | None = None, plan: str = "starter",
             where: str | None = None, files: bool = True, **fields):
    """A project uploaded and analysed now, open for editing."""
    where = where or media.backend()
    job = store.create(None, {"style": "tight", "caption_preset": "clean",
                              "segment_effects": [{"speed": 2.0},
                                                  {"speed": 1.0}]},
                       owner_id=owner, plan=plan, filename="Mein Take.mov")
    p = f"jobs/{job.id}/"
    sizes = {p + name: size for name, size in EDIT_FILES.items()}
    if files:
        put(job.id, EDIT_FILES, where)
    store.update(job.id, **{
        "status": "awaiting_review", "progress": 100.0,
        "segments": [(0.0, 4.0), (5.0, 10.0)], "duration": 10.0,
        "language": "de", "subtitles": [dict(u) for u in UNITS],
        "cut_ranges": [{"id": 0, "start": 4.0, "end": 5.0,
                        "kind": "silence"}],
        "scene_events": [{"type": "restart", "start": 4.0, "end": 4.6,
                          "raw_text": f"cleo cut {SECRET}"}],
        "cut_suggestions": [{"id": 0, "start": 5.0, "end": 5.4,
                             "kind": "voice_cmd"}],
        "audio_warnings": ["audio_quiet"], "audio_levels": {"mean_db": -30.0},
        "audio_loudness": {"I": -20.0},
        "edited_phrases": [{"start": 4.2, "end": 4.6, "text": SECRET}],
        "doc": {"v": 3, "language": "de", "words": [dict(w) for w in WORDS],
                "clips": None, "style": {"presetId": "power",
                                         "overrides": {}},
                "format": {"aspect": "9:16"}},
        "mezz_key": p + "mezz.mp4", "proxy_key": p + "proxy.mp4",
        "preview_key": p + "preview/v1.mp4", "preview_version": 1,
        "preview_segments": [[0.0, 4.0], [5.0, 10.0]],
        "peaks_key": p + "peaks.bin", "poster_key": p + "poster.jpg",
        "filmstrip_key": p + "filmstrip.jpg",
        "filmstrip_meta": dict(FILMSTRIP),
        "font_subsets": {FONT: {"family": "cc", "rev": "0123abcd",
                                "chars": "", "missing": "",
                                **{k: f"{p}fonts/{FONT}.0123abcd.{k}"
                                   for k in ("woff2", "ttf", "json")}}},
        "video_size": [1080, 1920], "source_size": [1080, 1920],
        "mezz_fps": 30.0, "mezz_cfr": True,
        "media_store": where, "media_bytes": sizes, **fields})
    return store.get(job.id)


def export(job_id: str, files: bool = True, status: str = "done"):
    """The next export of the project succeeds now (the fields the render
    paths commit: main._render_commit)."""
    cur = store.get(job_id)
    gen = int(cur.render_gen or 0) + 1
    where = media.store_of(cur)
    p = f"jobs/{job_id}/r{gen}/"
    if files:
        put(job_id, EXPORT_FILES, where, f"r{gen}/")
    ref = {n: {"key": p + n, "size": s} for n, s in EXPORT_FILES.items()}
    done, superseded = M._render_commit(cur, {
        "outputs": {"primary": ref["primary.mp4"],
                    "9:16": ref["primary.mp4"], "1:1": ref["1x1.mp4"]},
        "thumb": ref["thumb.jpg"],
        "hooks": [{"k": 1, **ref["hook_1.mp4"], "title": "Clip",
                   "reason": "", "start": 0.0, "end": 1.0}]},
        p, {"caption": "Post-Text", "hashtags": ["#a"]}, SENT)
    store.update(job_id, render_gen=gen, caption_engine="v2",
                 render_quality="1080", export_client="v2",
                 render_doc={"words": [dict(w) for w in WORDS]}, **done)
    M._gc_later(superseded, M._SUPERSEDED_KEEP_S, store_=where)
    return store.get(job_id)


def reopen(job_id: str):
    """POST /reopen's change, whatever the date."""
    store.update_if(job_id, "done", status="awaiting_review")
    return store.get(job_id)


def fail_export(job_id: str):
    """An export that failed: back in review with its error."""
    store.update(job_id, status="processing",
                 render_gen=int(store.get(job_id).render_gen or 0) + 1,
                 render_quality="720")
    store.update(job_id, status="awaiting_review", message="render_failed",
                 error="render_failed", error_code="render_failed")
    return store.get(job_id)


def files_of(job_id: str, where: str | None = None) -> dict[str, int]:
    """What is stored under jobs/{id}/ in `where` (every store): the
    names below it with their sizes."""
    prefix = f"jobs/{job_id}/"
    out: dict[str, int] = {}
    for one in ([where] if where else media.gc_stores(None)):
        if one == "r2":
            for o in storage.list_r2(prefix):
                out[o["key"][len(prefix):]] = o["size"]
            continue
        root = media.local_root() / prefix
        for f in root.rglob("*") if root.is_dir() else ():
            if f.is_file():
                out[f.relative_to(root).as_posix()] = f.stat().st_size
    return out


def export_files(gen: int = 1) -> dict[str, int]:
    """files_of once editing has ended: export `gen` and nothing else."""
    return {f"r{gen}/{n}": s for n, s in EXPORT_FILES.items()}
