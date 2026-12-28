"use client";
/**
 * The Vorschau (PR2, plan D11 to D14, D21; approved mockups
 * docs/mockups/start/4-vorschau, -fertigstellen, -sichern): a project of
 * the v2 editor in every state, on /app/p/[jobId] (ProjectPage).
 *
 *   processing  what its row on Projekte says, larger: its frame
 *               blurred, the percent on it and the time left, or its
 *               place in line while it waits for a slot (ProcessingView);
 *               "you can close this page"
 *   ready       the preview of the stored edit, with its captions;
 *               Exportieren (the server renders the edit as stored,
 *               useFinish), under it how often this video can still be
 *               exported (ExportsNote), and Feinschliff (the editor; its
 *               back comes back here). None left (opened again before
 *               that was counted): in their place a box that says so and
 *               the last version's download
 *   edited      ready again after an export: the previous version stays
 *               downloadable until the new one is done
 *   finishing   Exportieren runs: the working button, "you can close
 *               this page", the place in line
 *   done        "Exportiert" (the top bar on phones, a header row on a
 *               desktop) and "Fertig" (to Projekte); also what is left of
 *               a project opened again once its time to edit is over
 *               (previewState). The export (its frame always has a
 *               picture: ExportedVideo), then three steps (done/PostSteps):
 *               1 save it: "In Fotos sichern" on an iPhone, "Speichern
 *               oder teilen" on another phone or tablet whose browser can
 *               share the file (the share sheet; "Wird vorbereitet… 42 %"
 *               while the file comes in), else, or when that fails,
 *               "Herunterladen" (with a note why; "tap again" when the
 *               file came in too late for the tap); 2 the post text, "Text
 *               kopieren"; 3 "Posten" (TikTok, Instagram, YouTube,
 *               WhatsApp: done/platforms.ts). A notice instead of them
 *               where the finished video is missing (has_output false).
 *               Under them "Ändern" (POST /reopen) and "Neues Video";
 *               bonus clips; survey and tip
 *   failed      the reason, "Anderes Video probieren"
 *
 * Ready and edited also say when an export failed (Exportieren tries
 * again), when the browser is offline (no Exportieren), and when this
 * device keeps changes the server doesn't have (the editor's copies of
 * the timeline or the text, finish.ts unsavedOnDevice): then only
 * "Feinschliff öffnen" (the editor brings them back; an export now would
 * miss them). So does a server that can't render the edit as stored
 * (sentence edits without an edit document: the editor's export has
 * them), and a word our captions can't show (captions-ui/missing: an
 * export stops at it). From the tap on Exportieren until the render runs or didn't
 * start there is no Feinschliff; the button keeps its name until the
 * POST is out ("Änderungen werden gespeichert…" under it meanwhile).
 *
 * The title row (name, length, ⋯ to rename or delete) is in every state,
 * and while the storage rule holds, under it until when the project can
 * be edited and how long its finished video stays (Dates).
 * ProjectPage loads this with next/dynamic: the players and the caption
 * layer come in this chunk, out of the route's first load. (Not a
 * next/dynamic of their own: one inside a dynamic chunk makes Turbopack
 * copy the i18n and API modules into every route's first load, +16 KB.)
 */
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Check, CircleCheck, Download, Film, Images, Share2, TriangleAlert } from "lucide-react";
import {
  Fragment,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
  type ReactNode,
  type RefObject,
} from "react";
import { PageTitle } from "@/components/PageTitle";
import { useInShell } from "@/components/shell/useShell";
import { Button, buttonClass, PRESS } from "@/components/ui/Button";
import { cx } from "@/components/ui/cx";
import { Icon } from "@/components/ui/Icon";
import { useLang, useT } from "@/i18n";
import type { MessageKey } from "@/i18n/messages/en";
import { track } from "@/lib/analytics";
import { useMediaReady, useMediaUrl } from "@/lib/api";
import { fmtLength } from "@/lib/clock";
import { sentences } from "@/lib/i18n/sentences";
import { formatPct } from "@/lib/percent";
import { describeError, jobErrorText, RENDER_FAILURES } from "@/lib/errors";
import { isHandheld } from "@/lib/installOffer";
import { hasPendingSaves } from "@/lib/pendingSaves";
import { useIsDesktop } from "@/lib/useIsDesktop";
import { useNow } from "@/lib/useNow";
import { missingText, NOTHING_MISSING, sameMissing, type MissingWord } from "@/features/captions-ui/missing";
import { readDocCopy, unsavedDocKey } from "@/features/editor/session/unsavedDoc";
import { fetchDoc, type Fetched } from "@/features/editor/state/docFetch";
import { copyIsStored, readUnsaved, unsavedKey } from "@/features/editor/session/unsavedKey";
import { useOnline } from "@/features/editor/v2/hooks";
import { deadlinesOf } from "@/features/jobs/deadlines";
import { hasExportHint, readLocalJobs } from "@/features/jobs/localJobs";
import { DeleteDialog, RenameDialog } from "@/features/jobs/ProjectDialogs";
import { workLine } from "@/features/jobs/workProgress";
import { ProjectMenu } from "@/features/jobs/ProjectMenu";
import { buildProject, displayName, remoteFrom, timelineSeconds, type Project } from "@/features/jobs/projects";
import type { JobStatus } from "@/features/jobs/types";
import { useIsIOS } from "@/features/start/videoPicker";
import { getLiveUploads, subscribe as subscribeUploads, useLocalWide } from "@/features/upload/uploadState";
import { BonusClips } from "./done/BonusClips";
import { NextTiles } from "./done/NextTiles";
import { PlatformRow } from "./done/PlatformRow";
import { downloadNow, hintFor, type Hint, type Platform } from "./done/platforms";
import { nextStep, Step, Steps } from "./done/PostSteps";
import { initialPostText, PostText } from "./done/PostText";
import { Survey } from "./done/Survey";
import { Tip } from "./done/Tip";
import {
  downloadHref,
  exportFiles,
  prefetchAhead,
  preparingLabel,
  useShareFile,
  type Connection,
} from "./done/useShareFile";
import { Dates } from "./Dates";
import { downloadLabel, editAgain, exportLine, exportsLeftOf } from "./exportsInfo";
import { ExportsNote } from "./ExportsNote";
import ExportedVideo from "./ExportedVideo";
import { useExportProgress } from "./exportProgress";
import { unsavedOnDevice } from "./finish";
import { clearJustExported, isJustExported, markRefine } from "./nav";
import { rememberPreview } from "./pickPreview";
import { isWide } from "./player";
import { ProcessingFrame } from "./ProcessingView";
import PreviewVideo from "./PreviewVideo";
import { previewStateOf, renderFailed } from "./previewState";
import { readJob, reopenJob } from "./projectApi";
import { QualityPicker } from "./quality/QualityPicker";
import { chosenQuality, qualitiesOf, renderedQuality, type Quality } from "./quality/quality";
import { exportRefusal, refusedAsStale } from "./refusals";
import { useFinish } from "./useFinish";
import ps from "./player.module.css";
import s from "./preview.module.css";

const TITLE_ID = "preview-title";
const SAVE_ID = "preview-save";
const OPEN_ID = "preview-open-refine";
/** "Feinschliff" under Exportieren. */
const REFINE_ID = "preview-refine";
const WHY_ID = "preview-open-why";
const EXPORTS_ID = "preview-exports";

/** Another tab's copies (the storage event): read once they stop changing for this long. */
const STORAGE_CHECK_MS = 250;

/** The dates' clock: a day that ends while the page is open changes them. */
const DATES_CHECK_MS = 60_000;

/** "Teilen" fetches ahead once the frame has its picture, or this long after done. */
const PICTURE_WAIT_MS = 2_500;

/** After the editor's hand-off: "Dein Video ist fertig" comes this long
 *  after the screen is there (a live region whose text is there when it
 *  is inserted is not announced; VoiceOver on iOS skips it). */
const HANDED_OVER_SAY_MS = 150;

/** An upload runs in this page: closing it would stop the upload. */
function useUploadsHere(): boolean {
  return useSyncExternalStore(subscribeUploads, () => getLiveUploads().length > 0, () => false);
}

/**
 * Changes this device keeps that the server doesn't have (finish.ts
 * unsavedOnDevice: the editor's copies of the timeline and of the text).
 * Not while this job's saves are still out: their copies are what they
 * send, Exportieren waits for them (D12), and the page waits with it.
 * Read again once they settle (useJobPoll's `settled`, with the job
 * asked for after them), when the stored timeline changes, and when an
 * editor of this job in another tab writes or drops a copy (the storage
 * event); `check` reads them right before Exportieren's POST. A copy
 * of the text needs the server's doc to tell: `checking` until that
 * answer (Exportieren waits, it never shows for a moment and goes);
 * checks while one read of it is out share it.
 */
function useUnsavedHere(
  job: JobStatus,
  settled: number,
): { unsaved: boolean; checking: boolean; check: () => Promise<boolean | null> } {
  const id = job.id;
  const latest = useRef(job);
  useEffect(() => {
    latest.current = job;
  });
  // The timeline's copy at once (no Exportieren shown for a moment);
  // the text's needs the server's doc, read below.
  const [unsaved, setUnsaved] = useState(() => {
    const b = hasPendingSaves(id) ? null : readUnsaved(id);
    return !!b && !copyIsStored(b, job.edit_segments, job.duration ?? 0);
  });
  // Reads of the text's copy whose answer is still to come (the first one
  // from the first frame on).
  const [checking, setChecking] = useState(() => !hasPendingSaves(id) && readDocCopy(id) !== null);
  // The server's doc while it is being read: a check meanwhile takes its
  // answer (one a save overtook can only say "unsaved": nothing renders).
  const docRead = useRef<Promise<Fetched | null> | null>(null);
  const readDoc = useCallback((jobId: string) => {
    if (docRead.current) return docRead.current;
    const read = fetchDoc(jobId).catch(() => null);
    docRead.current = read;
    void read.then(() => {
      if (docRead.current === read) docRead.current = null;
    });
    return read;
  }, []);
  // The answer of the last read only.
  const reads = useRef(0);
  const check = useCallback(async () => {
    const n = ++reads.current;
    const withText = readDocCopy(latest.current.id) !== null;
    if (withText) setChecking(true);
    const u = await unsavedOnDevice(latest.current, readDoc);
    if (n === reads.current) {
      setChecking(false);
      if (u !== null) setUnsaved(u);
    }
    return u;
  }, [readDoc]);
  const stored = `${job.edit_rev ?? 0}:${JSON.stringify(job.edit_segments ?? [])}`;
  useEffect(() => {
    if (!hasPendingSaves(id)) void check();
  }, [check, id, settled, stored]);
  useEffect(() => {
    const keys = [unsavedKey(id), unsavedDocKey(id)];
    // An editor writes its copy while edits come (at most twice a
    // second): one check for a burst, and none while this page is hidden
    // (it checks when it shows: nothing can be tapped meanwhile).
    let timer: ReturnType<typeof setTimeout> | undefined;
    let missed = false;
    const run = () => {
      if (document.hidden) missed = true;
      else if (!hasPendingSaves(id)) void check();
    };
    const onStorage = (e: StorageEvent) => {
      if (e.key !== null && !keys.includes(e.key)) return;
      clearTimeout(timer);
      timer = setTimeout(run, STORAGE_CHECK_MS);
    };
    const onShow = () => {
      if (document.hidden || !missed) return;
      missed = false;
      run();
    };
    window.addEventListener("storage", onStorage);
    document.addEventListener("visibilitychange", onShow);
    return () => {
      clearTimeout(timer);
      window.removeEventListener("storage", onStorage);
      document.removeEventListener("visibilitychange", onShow);
    };
  }, [check, id]);
  // (the poll's answers and `settled` render again when they settle)
  return { unsaved: unsaved && !hasPendingSaves(id), checking: checking && !hasPendingSaves(id), check };
}

/** The frame where there is nothing to play (it failed, its finished
 *  video is missing): its first frame, else the film. */
function StillFrame({ job, wide }: { job: JobStatus; wide: boolean }) {
  const poster = useMediaUrl(job.id, "poster");
  return (
    <div className={ps.player} data-shape={wide ? "wide" : "tall"}>
      <div className={ps.frame}>
        {job.has_poster && poster ? (
          /* eslint-disable-next-line @next/next/no-img-element */
          <img className={s.still} src={poster} alt="" />
        ) : (
          <span className={s.blank}>
            <Icon icon={Film} size={28} strokeWidth={1.5} />
          </span>
        )}
      </div>
    </div>
  );
}

/** A word this long may not fit the desktop title's line. */
const LONG_WORD = 10;

/** The last two letters of the text's last word when that word is long; null otherwise. */
function longTail(text: string): string | null {
  const word = Array.from(text.split(/\s/).pop() ?? "");
  return word.length >= LONG_WORD ? word.slice(-2).join("") : null;
}

/** A "." or "-" between two digits belongs to a number, a date or a
 *  time ("31.10.2026", "12.00.00", "2.10"): no break of ours there. A
 *  "_" still breaks: camera names run their date and time together
 *  ("VID_20261031_123456"). */
const DIGIT_LAST = /\d$/;
const DIGIT_FIRST = /^\d/;
const inNumber = (sep: string, before: string, after: string) => sep !== "_" && DIGIT_LAST.test(before) && DIGIT_FIRST.test(after);

/** A file name is one long word: the desktop title (40 px, it wraps)
 *  breaks it at its parts ("_", "-", "."), not anywhere, and hyphenates a
 *  word too long for the line (preview.module.css). After such a word the
 *  separator is a box of its own: Chromium hyphenates no word that runs
 *  into a "_", "." or "-". The box stays on the line of the word's last
 *  two letters (a line never starts with a "-" that reads like a minus).
 *  Numbers keep their dots and hyphens (inNumber), as plain text.
 *  (Not on phones: Chrome breaks at <wbr> even in a nowrap line.) */
function breakable(name: string): ReactNode[] {
  const parts = name.split(/([_.-])/);
  const out: ReactNode[] = [];
  // plain text runs as one text node
  let text = "";
  const breaksAfter = (i: number) => i < parts.length && !inNumber(parts[i], parts[i - 1], parts[i + 1] ?? "");
  parts.forEach((part, i) => {
    if (i % 2 === 0) {
      // a long word's last two letters go with the separator after it
      const tail = breaksAfter(i + 1) ? longTail(part) : null;
      text += tail ? part.slice(0, part.length - tail.length) : part;
      return;
    }
    if (!breaksAfter(i)) {
      text += part;
      return;
    }
    const tail = longTail(parts[i - 1]);
    if (!tail) text += part;
    out.push(text);
    text = "";
    out.push(
      <Fragment key={i}>
        {tail ? (
          <span className={s.tail}>
            {tail}
            <span className={s.sep}>{part}</span>
          </span>
        ) : null}
        <wbr />
      </Fragment>,
    );
  });
  if (text) out.push(text);
  return out;
}

/**
 * Desktop, a 16:9 frame: it gives up height so that what is under it
 * (the note, the title, the actions) stays in view on a laptop screen.
 * The frame's top (--above) and the height of what is under it
 * (--below), as laid out, go to its cap (preview.module.css). Measured
 * at each render and when they change size (a title on two lines, a
 * notice, the note), then a frame later: a cap changed in the
 * observer's own callback would change a size it watches. `hold`: from
 * the tap on Exportieren until it is done or didn't start, the frame
 * keeps its size while the buttons under it come and go (the pressed
 * one would move under the pointer); measured once if it never was (a
 * page opened while it runs).
 */
function useRoomForInfo(watch: RefObject<HTMLDivElement | null>, on: boolean, hold: boolean) {
  const held = useRef(hold);
  useLayoutEffect(() => {
    held.current = hold;
    const w = watch.current;
    if (on && w && !(hold && measured(w))) measureRoom(w);
  });
  useEffect(() => {
    const w = watch.current;
    if (!on || !w) return;
    let raf = 0;
    const ro = new ResizeObserver(() => {
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => {
        if (!(held.current && measured(w))) measureRoom(w);
      });
    });
    for (const el of Array.from(w.children)) ro.observe(el);
    return () => {
      ro.disconnect();
      cancelAnimationFrame(raf);
    };
  }, [on, watch]);
}

/** useRoomForInfo measured the .watch box `w` already. */
const measured = (w: HTMLElement) => w.style.getPropertyValue("--below") !== "";

/** useRoomForInfo's measure of the .watch box `w`. */
function measureRoom(w: HTMLElement) {
  const frame = w.querySelector(`.${CSS.escape(ps.frame)}`);
  const info = w.querySelector(`.${CSS.escape(s.info)}`);
  if (!frame || !info) return;
  const f = frame.getBoundingClientRect();
  w.style.setProperty("--above", `${Math.round(f.top + window.scrollY)}px`);
  // (after an export: down to the save button, the first of the steps)
  const end = info.querySelector(`ol #${SAVE_ID}`) ?? info;
  w.style.setProperty("--below", `${Math.ceil(end.getBoundingClientRect().bottom - f.bottom)}px`);
}

/** Phones in the app shell: the top bar has the title, ⋯ and Fertig. */
function useInBar(): boolean {
  const desktop = useIsDesktop();
  const shell = useInShell();
  return shell && !desktop;
}

/** "Fertig" after an export: to Projekte (a push: Back after the editor's
 *  export would be the editor, after a deep link outside the app). */
function DoneClose({ inBar }: { inBar?: boolean }) {
  const t = useT();
  return (
    <Link href="/app" className={cx(s.close, PRESS)} data-in-bar={inBar || undefined} data-testid="done-close">
      {t("app.done.close")}
    </Link>
  );
}

/** Name · length · ⋯ (rename, delete, and what the tile's menu has). */
function TitleRow({
  name,
  seconds,
  project,
  done,
  onMenu,
  onOpen,
}: {
  name: string;
  /** The edit's length; 0 while there is none. */
  seconds: number;
  project: Project;
  /** Exported: the top bar says so (✓ Exportiert) and has Fertig. */
  done: boolean;
  onMenu: (action: "rename" | "delete") => void;
  onOpen: (href: string) => void;
}) {
  const t = useT();
  const desktop = useIsDesktop();
  // Phones in the app shell: the ⋯ sits at the end of the top bar.
  const inBar = useInBar();
  const menu = <ProjectMenu p={project} size="lg" onAction={onMenu} onOpen={onOpen} />;
  return (
    // (data-len: the ⋯ ends the length's line on a desktop; without one,
    // processing or failed, the title's)
    <div className={s.trow} data-len={seconds > 0 || undefined}>
      <PageTitle
        bar={done ? t("app.done.title") : t("editor.preview")}
        barIcon={done ? "success" : undefined}
        trailing={
          inBar ? (
            <>
              {menu}
              {done && <DoneClose inBar />}
            </>
          ) : undefined
        }
      />
      {/* Named as it reads: breakable()'s separator boxes would add spaces to the name. */}
      <h1 id={TITLE_ID} className={s.title} tabIndex={-1} aria-label={name} data-testid="preview-title">
        {desktop ? breakable(name) : name}
      </h1>
      {seconds > 0 && (
        <span className={s.len} data-testid="preview-length">
          {fmtLength(seconds)}
        </span>
      )}
      {!inBar && <span className={s.menu}>{menu}</span>}
    </div>
  );
}

export default function PreviewScreen({
  job,
  setJob,
  settled,
  previewFailed,
  proxyFailed,
  onProxyFailed,
}: {
  job: JobStatus;
  setJob: (job: JobStatus) => void;
  /** useJobPoll's: grows with the first job asked for after this job's
   *  pending saves settled. */
  settled: number;
  /** useJobPoll's: the preview of the stored timeline couldn't be built. */
  previewFailed: boolean;
  /** useJobPoll's: the proxy can't be played here; the player says so. */
  proxyFailed: boolean;
  onProxyFailed: () => void;
}) {
  const t = useT();
  const lang = useLang();
  const router = useRouter();
  const now = useNow(DATES_CHECK_MS);
  const state = previewStateOf(job, undefined, now);
  const here = useUnsavedHere(job, settled);
  const finish = useFinish(job, setJob, here.check, settled);
  // The export's quality: the user's pick, else the server's default
  // (1080p, or the video's own when lower).
  const [picked, setPicked] = useState<Quality | null>(null);
  const quality = chosenQuality(job, picked);
  // While it exports: its percent, big, and the time left, under the
  // working button (as while Cleo works on a video; exportProgress).
  const run = useExportProgress(state === "finishing" ? job : null, quality);
  const online = useOnline();
  const uploadsHere = useUploadsHere();
  const ios = useIsIOS();
  // A phone or a tablet (read once: this screen renders in the browser
  // only, ProjectPage): the export is shared there, downloaded on a computer.
  const [handheld] = useState(() => isHandheld(window));
  // Phones in the app shell: "Exportiert" and Fertig are in the top bar.
  const inBar = useInBar();
  const mediaReady = useMediaReady();
  const [dialog, setDialog] = useState<"rename" | "delete" | null>(null);
  const [reopen, setReopen] = useState<{ busy: boolean; error: string | null }>({ busy: false, error: null });
  // Exportieren ran while the page was open (an instant export too).
  const [finishedHere, setFinishedHere] = useState(false);
  if (!finishedHere && (state === "finishing" || finish.starting)) setFinishedHere(true);
  // The editor's export just handed over to this screen (nav.ts): fetched
  // ahead as if it finished here; said and focused once the screen is
  // there (below).
  const [handedOver] = useState(() => isJustExported(job.id));
  useEffect(clearJustExported, []);
  const [handOverSaid, setHandOverSaid] = useState(false);
  const local = useMemo(() => readLocalJobs().find((j) => j.jobId === job.id), [job.id]);
  // The name as the title shows it (no file extension; "" untitled): the
  // ⋯ menu, rename and delete say it too.
  const shownName = displayName(job.title || local?.name || local?.filename || job.filename || "");
  const name = shownName || t("app.library.untitled");
  // The analysis ended while the page was open: said once, as on its row
  // (ProjectRow useNews; the page changes around the title row, whose ⋯
  // keeps the focus), with the name it had then. Any other change of
  // state clears it (an export, one that failed): a rename says nothing.
  const [seenState, setSeenState] = useState(state);
  // After an export: the post text as the field holds it, and the hint
  // under the platform row (a computer's). A new export starts over.
  const [post, setPost] = useState(() => initialPostText(job));
  const [hint, setHint] = useState<Hint | null>(null);
  const exportKey = `${job.id}:${job.renders_ok ?? 0}`;
  const [seenExport, setSeenExport] = useState(exportKey);
  if (seenExport !== exportKey) {
    setSeenExport(exportKey);
    setPost(initialPostText(job));
    setHint(null);
  }
  // The exports this visit downloaded already (a platform tile then
  // downloads it no more, its link only opens its tab: no second copy of
  // the file).
  const downloaded = useRef(new Set<number>());
  const [news, setNews] = useState<{ key: MessageKey; name: string } | null>(null);
  if (seenState !== state) {
    setSeenState(state);
    const key: MessageKey | null =
      seenState !== "processing"
        ? null
        : state === "ready" || state === "edited"
          ? "app.projects.announceReady"
          : state === "failed"
            ? "app.projects.announceFailed"
            : null;
    setNews(key ? { key, name } : null);
    // The platform row's hint belongs to the state it was said in.
    setHint(null);
  }
  // The Vorschau tab comes back to this one (pickPreview).
  useEffect(() => rememberPreview(job.id), [job.id]);
  // The job as last shown, for a rename that answers after a newer poll.
  const latest = useRef(job);
  useEffect(() => {
    latest.current = job;
  });

  // While Cleo works on it a landscape original has no filmstrip yet:
  // this device's frame of it tells (no 9:16 frame turning 16:9).
  const localWide = useLocalWide(job.id);
  const wide = isWide(job, state === "processing" ? localWide : null);
  const watch = useRef<HTMLDivElement>(null);
  useRoomForInfo(watch, useIsDesktop() && wide, finish.busy || state === "finishing");
  const project = {
    ...buildProject(job.id, local, remoteFrom(job), { now, exportHint: hasExportHint(job.id) }),
    name: shownName,
  };

  // Sharing the export (D21): the share sheet on a phone or tablet whose
  // browser can share the file (iOS up to 140 MB, else 50 MiB). An
  // export finished during the visit is fetched ahead, at low priority,
  // once the frame has its picture (ExportedVideo onPicture) or
  // PICTURE_WAIT_MS after done, whichever comes first, and never while
  // the video plays: a fetch that started holds where it is and goes on
  // once the video stops. The still and the video come first; the file
  // is 50 to 120 MB from a phone camera.
  const gen = job.renders_ok ?? 0;
  const [pictured, setPictured] = useState<number | null>(null);
  useEffect(() => {
    if (state !== "done") return;
    const timer = window.setTimeout(() => setPictured(gen), PICTURE_WAIT_MS);
    return () => window.clearTimeout(timer);
  }, [state, gen]);
  const [playing, setPlaying] = useState(false);
  const files = exportFiles(job);
  // The export (renders_ok) saved here, and the text copied last.
  const [savedGen, setSavedGen] = useState<number | null>(null);
  const [copiedText, setCopiedText] = useState<{ gen: number; text: string } | null>(null);
  const connection = (navigator as Navigator & { connection?: Connection }).connection;
  const share = useShareFile(job, files.primary, {
    on: handheld && state === "done" && job.has_output,
    prefetch: prefetchAhead(finishedHere || handedOver, connection) && pictured === gen && !playing,
    onShared: () => setSavedGen(gen),
  });

  // The page changed in place: focus that was on a control that went
  // away goes on to the export's save (it is done) or to the title. The
  // actions are keyed by what they do, so none takes another's focus.
  const shown = useRef(state);
  useEffect(() => {
    if (shown.current === state) return;
    shown.current = state;
    if (document.activeElement && document.activeElement !== document.body) return;
    document.getElementById(state === "done" ? SAVE_ID : TITLE_ID)?.focus({ preventScroll: true });
  }, [state]);
  // After the editor's hand-off: "Dein Video ist fertig" a moment after
  // the screen is there, and the focus on Teilen / Herunterladen
  // (keyboard users come from the export sheet). Only with the mark:
  // any other visit leaves the focus alone.
  const doneNow = state === "done";
  useEffect(() => {
    if (!handedOver || !doneNow || handOverSaid) return;
    const timer = window.setTimeout(() => {
      setHandOverSaid(true);
      // (the router focuses the new screen's <main> on the way here: no one's focus yet)
      const at = document.activeElement;
      if (at && at !== document.body && at.id !== "main") return;
      document.getElementById(SAVE_ID)?.focus({ preventScroll: true });
    }, HANDED_OVER_SAY_MS);
    return () => window.clearTimeout(timer);
  }, [handedOver, doneNow, handOverSaid]);
  // "Teilen" gave up: the focus it had goes on to the Download in its place.
  const shareFailed = share.state === "failed";
  useEffect(() => {
    if (!shareFailed || (document.activeElement && document.activeElement !== document.body)) return;
    document.getElementById(SAVE_ID)?.focus({ preventScroll: true });
  }, [shareFailed]);

  // Changes only Feinschliff can bring into the video (this device's, or
  // edits the server can't render as stored), or a word the captions can't
  // show (an export stops at it): only "Feinschliff öffnen".
  const [missing, setMissing] = useState(NOTHING_MISSING);
  const noteMissing = useCallback(
    (words: readonly MissingWord[]) => setMissing((old) => (sameMissing(old, words) ? old : words)),
    [],
  );
  const editable = state === "ready" || state === "edited";
  // Exported as often as it can be, and still open: nobody edits for
  // nothing, so neither Exportieren nor Feinschliff, whatever this device keeps.
  const exportsLine = exportLine(job, t, lang);
  const usedUp = editable && !finish.busy && exportsLine?.kind === "none";
  const toRefine = editable && !finish.busy && !usedUp && (here.unsaved || finish.needsEditor || missing.length > 0);
  // Exportieren's button went away with the focus: on to what took its
  // place ("Feinschliff öffnen", the last version's download).
  // (A word the captions can't show is found as the page loads: nobody
  // pressed anything yet, the focus stays where it is.)
  const instead = usedUp ? (job.has_output ? SAVE_ID : TITLE_ID) : toRefine && (here.unsaved || finish.needsEditor) ? OPEN_ID : null;
  const wasInstead = useRef(instead);
  useEffect(() => {
    if (wasInstead.current === instead) return;
    wasInstead.current = instead;
    // (Safari gives a tapped button no focus: the page has it, or the
    // <main> the router focused on the way here.)
    const at = document.activeElement;
    if (!instead || (at && at !== document.body && at.id !== "main")) return;
    document.getElementById(instead)?.focus({ preventScroll: true });
  }, [instead]);

  // Exportieren was refused: the reason under it moves Feinschliff, often
  // the way on ("Kürze es …"), down. The frame makes room (--messages); on
  // a phone too small for all of it the page scrolls until Feinschliff is
  // clear of the tab bar. (Not scrollIntoView "nearest": it leaves what
  // the bar only covers alone, AppShell useFocusClearOfBars.)
  useEffect(() => {
    const el = finish.error && !finish.busy ? document.getElementById(REFINE_ID) : null;
    if (!el) return;
    const under = el.getBoundingClientRect().bottom + parseFloat(getComputedStyle(el).scrollMarginBottom) - window.innerHeight;
    if (under > 8) window.scrollBy({ top: under, behavior: "instant" });
  }, [finish.error, finish.busy]);

  const openEditor = (href = `/app/edit/${job.id}`) => {
    // Not from the tap on Exportieren until its render runs or didn't
    // start (a menu tap meanwhile does nothing): the editor would open a
    // job that is about to render the cut it was opened to change.
    if (finish.busy || state === "finishing") return;
    // The editor's back returns here (router.back(), not a new entry).
    markRefine(job.id);
    router.push(href);
  };
  const refineExport = async () => {
    setReopen({ busy: true, error: null });
    try {
      await reopenJob(job.id, "done_view");
      openEditor();
    } catch (e) {
      setReopen({ busy: false, error: exportRefusal(e, t) });
      // Exported in another tab meanwhile, or its time to edit is over:
      // the project as it is now says so where the button is.
      const fresh = refusedAsStale(e) ? await readJob(job.id) : null;
      if (fresh) setJob(fresh);
    }
  };

  // After an export: the big action, and on a computer the platform row
  // (done/platforms.ts). Teilen where this phone or tablet can share the
  // file; else (a computer, no file sharing, a share that failed) the
  // Herunterladen.
  const primary = files.primary?.format ?? "primary";
  const primaryHref = downloadHref(job, primary);
  const primaryName = job.download_names?.[primary];
  const sharing = handheld && share.state !== "off" && share.state !== "failed";
  // The files beside the big button's: the other formats, and the main one
  // where that is Android's share sheet (an iPhone's download would land in
  // Files, not in Photos). None for a finished video that is missing.
  const listed = !job.has_output ? [] : files.all.filter((d) => d.format !== primary || (sharing && !ios));
  // What is done of the steps after this export (page memory only).
  const saved = savedGen === gen;
  const copied = copiedText?.gen === gen && copiedText.text === post;
  const onTile = (platform: Platform) => {
    if (handheld) {
      track("platform_tapped", { platform, via: "app" });
      return;
    }
    // The link opens the tab itself; the first one of this export also downloads it.
    const first = mediaReady && !downloaded.current.has(gen);
    if (first) {
      downloadNow(primaryHref, primaryName);
      downloaded.current.add(gen);
      setSavedGen(gen);
    }
    track("platform_tapped", { platform, via: "tab" });
    setHint(hintFor({ platform, first }));
  };

  // (In review again when its time to edit ended: the timeline may be
  // another cut than the finished video's.)
  const seconds = state === "done" && job.status !== "done" ? 0 : timelineSeconds(job.edit_segments);
  const dates = deadlinesOf(project, now, exportsLeftOf(job)?.left ?? null);
  const titleRow = (
    <TitleRow
      name={name}
      seconds={seconds}
      project={project}
      done={state === "done"}
      onMenu={setDialog}
      onOpen={openEditor}
    />
  );

  let frame: ReactNode;
  if (state === "processing") frame = <ProcessingFrame job={job} project={project} wide={wide} />;
  else if (state === "done" && job.has_output)
    frame = <ExportedVideo key={gen} job={job} onPicture={() => setPictured(gen)} onPlaying={setPlaying} />;
  else if (state === "failed" || state === "done") frame = <StillFrame job={job} wide={wide} />;
  else
    frame = (
      <PreviewVideo
        job={job}
        settled={settled}
        failed={previewFailed}
        proxyFailed={proxyFailed}
        onProxyFailed={onProxyFailed}
        onMissing={noteMissing}
      />
    );

  const failedCode = renderFailed(job);
  const failedText = failedCode
    ? RENDER_FAILURES.has(failedCode)
      ? t("app.card.renderFailedNote")
      : jobErrorText(job, t)
    : null;

  let actions: ReactNode = null;
  // Why an export failed or didn't start, over and under the button.
  let messages = 0;
  if (state === "processing") {
    // Under the title, as on its row: the page can go (the work runs on
    // the server), unless an upload runs in it. (Its place in line, while
    // it waits for a slot, is on the frame.)
    actions = uploadsHere ? null : (
      <p key="close" className={s.note} data-testid="processing-close">
        {t("app.processing.closeTab")}
      </p>
    );
  } else if (usedUp && exportsLine) {
    actions = (
      <>
        <ExportsNote key="exports" id={EXPORTS_ID} line={exportsLine} />
        {job.has_output && (
          <a
            key="save"
            id={SAVE_ID}
            className={cx(buttonClass("primary", "lg"), s.act)}
            href={mediaReady ? downloadHref(job, "primary") : undefined}
            download={job.download_names?.primary ?? true}
            aria-describedby={EXPORTS_ID}
            data-testid="done-download-last"
          >
            <Icon icon={Download} size={19} />
            {t("app.export.lastVersion")}
          </a>
        )}
      </>
    );
  } else if (toRefine) {
    actions = (
      <>
        {finish.needsEditor ? (
          <p key="needsEditor" id={WHY_ID} className={s.notice} data-testid="preview-needs-editor">
            {t("app.preview.needsEditor")}
          </p>
        ) : here.unsaved ? (
          <p key="unsaved" id={WHY_ID} className={s.notice} data-testid="preview-unsaved">
            {t("app.preview.unsavedHere")}
          </p>
        ) : (
          <p key="missing" id={WHY_ID} className={s.notice} data-testid="preview-missing">
            {sentences(lang, missingText(missing[0], t), t("app.captions.cantShowRefine"))}
          </p>
        )}
        <Button
          key="refine"
          id={OPEN_ID}
          size="lg"
          className={s.act}
          aria-describedby={WHY_ID}
          onClick={() => openEditor()}
          data-testid="preview-refine"
        >
          {t("app.preview.openRefine")}
        </Button>
      </>
    );
  } else if (editable || state === "finishing") {
    // "Wird exportiert…" once the POST is out (and while it renders);
    // before that (waiting for the editor's saves, reading this device's
    // copies) the button keeps its name, unavailable, the wait said under it.
    const working = state === "finishing" || finish.starting;
    messages = (failedText && state !== "finishing" ? 1 : 0) + (finish.error ? 1 : 0);
    // (also while this device's copy of the text is checked: it may hold Exportieren)
    const waiting = !working && (finish.busy || here.checking);
    const off = !working && !waiting && !online;
    actions = (
      <>
        {failedText && state !== "finishing" && (
          <p key="failed" className={s.notice} data-tone="warn" role="alert" data-testid="preview-failed">
            <Icon icon={TriangleAlert} size={16} />
            <span>{failedText}</span>
          </p>
        )}
        {/* The quality beside Exportieren (one row: a short laptop screen
            keeps the 16:9 frame's height); gone once it runs. */}
        <div key="finish" className={s.exportRow}>
          {!working && (
            <QualityPicker
              offered={qualitiesOf(job)}
              value={quality}
              onChange={setPicked}
              disabled={waiting}
              hideLabel
            />
          )}
          <Button
            size="lg"
            variant={working ? "tint" : "primary"}
            className={cx(s.act, working && s.working)}
            aria-disabled={working || waiting || off || undefined}
            aria-describedby={exportsLine && !working ? EXPORTS_ID : undefined}
            onClick={working || waiting || off ? undefined : () => finish.finish(quality)}
            data-testid="preview-finish"
            data-state={working ? "working" : waiting ? "waiting" : "idle"}
          >
            {t(working ? "editor.exporting" : "editor.export")}
          </Button>
        </div>
        {/* Not live: read where it is, not every second. */}
        {state === "finishing" && run.pct !== null && (
          <div key="progress" className={s.exportProgress}>
            <p className={s.exportPct} data-testid="export-pct">
              {formatPct(run.pct, lang)}
            </p>
            {run.left && (
              <p className={s.note} data-testid="export-eta" data-kind={run.left.kind}>
                {workLine(run.left, t, lang)}
              </p>
            )}
          </div>
        )}
        <div key="status" className={s.status} role="status">
          {finish.saving && (
            <p className={s.note} data-testid="preview-saving">
              {t("app.preview.saving")}
            </p>
          )}
          {state === "finishing" && !uploadsHere && (
            <p className={s.note} data-testid="preview-note">
              {t("app.processing.closeTabExport")}
            </p>
          )}
          {state === "finishing" && job.queue_position ? (
            <p className={s.note} data-testid="preview-queue">
              {t("app.export.queued", { n: job.queue_position })}
            </p>
          ) : null}
          {off && (
            <p className={s.note} data-tone="warn" data-testid="preview-offline">
              {t("editor.exportOffline")}
            </p>
          )}
        </div>
        {exportsLine && !working && <ExportsNote key="exports" id={EXPORTS_ID} line={exportsLine} className={s.exports} />}
        {finish.error && (
          <p key="error" className={s.error} role="alert" data-testid="preview-error">
            {finish.error}
          </p>
        )}
        {/* Not from the tap until the render runs or didn't start (the
            mockup's working state hides it). */}
        {state !== "finishing" && !finish.busy && (
          <Button
            key="refine"
            id={REFINE_ID}
            size="lg"
            variant="tint"
            className={s.act}
            onClick={() => openEditor()}
            data-testid="preview-refine"
          >
            {t("app.preview.refine")}
          </Button>
        )}
        {/* The export the server keeps until the new one is done: the
            job's current output, its generation still renders_ok. */}
        {state === "edited" && (
          <>
            <a
              key="previous"
              className={s.quiet}
              href={mediaReady ? downloadHref(job, "primary") : undefined}
              download={job.download_names?.primary ?? true}
              data-testid="done-download-previous"
            >
              <Icon icon={Download} size={16} />
              {t("app.preview.previousVersion")}
            </a>
            <p key="previousStays" className={s.note}>
              {t("app.export.previousStays")}
            </p>
          </>
        )}
      </>
    );
  } else if (state === "done" && !job.has_output) {
    actions = (
      <>
        <p key="missing" className={s.notice} data-tone="warn" data-testid="done-video-missing">
          <Icon icon={TriangleAlert} size={16} />
          <span>
            {sentences(
              lang,
              t("app.done.videoMissing"),
              // (The way on is a row in the list under it.)
              editAgain(job, { editUntil: project.editUntil, now }, t, lang).possible
                ? t("app.done.videoMissingAgain", { edit: t("app.done.change") })
                : null,
            )}
          </span>
        </p>
        {post.trim() && (
          <div key="post">
            <PostText
              key={exportKey}
              job={job}
              text={post}
              onText={setPost}
              copied={copied}
              onCopied={(text) => setCopiedText({ gen, text })}
              next={false}
            />
          </div>
        )}
      </>
    );
  } else if (state === "done") {
    const preparing = share.state === "preparing";
    const next = nextStep({ saved, copied, hasText: post.trim() !== "" });
    const saveVariant = next === 1 ? "primary" : "tint";
    const saveIcon = saved ? Check : sharing ? (ios ? Images : Share2) : Download;
    actions = (
      <Steps>
        <Step
          n={1}
          title={t("app.done.saveVideo")}
          // What it saves: "9:16 · 1080p · 230 MB".
          meta={
            files.primary && (
              <span className={s.meta} data-testid="done-download-meta">
                {downloadLabel(files.primary.format, files.primary.bytes, job.output_aspect ?? null, t, lang, renderedQuality(job))}
              </span>
            )
          }
          done={saved}
          next={next === 1}
        >
          {sharing ? (
            // Not unavailable while the file comes in: a tap then shares it
            // once it is in (aria-busy; the label says how far it is).
            <Button
              key="save"
              id={SAVE_ID}
              size="lg"
              variant={saveVariant}
              className={s.act}
              aria-busy={preparing || undefined}
              onClick={() => share.share()}
              data-testid="done-share"
              data-state={share.state}
            >
              <Icon icon={saveIcon} size={19} />
              {preparing ? preparingLabel(t, lang, share.progress) : t(saved ? "app.done.saveAgain" : ios ? "app.done.toPhotos" : "app.done.saveOrShare")}
            </Button>
          ) : (
            <a
              key="save"
              id={SAVE_ID}
              className={cx(buttonClass(saveVariant, "lg"), s.act)}
              href={mediaReady ? primaryHref : undefined}
              download={primaryName ?? true}
              // (a computer's platform tiles then download it no more)
              onClick={() => {
                if (!mediaReady) return;
                downloaded.current.add(gen);
                setSavedGen(gen);
              }}
              data-testid="done-download"
              data-format={primary}
            >
              <Icon icon={saveIcon} size={19} />
              {t(saved ? "app.done.saveAgain" : "app.done.download")}
            </a>
          )}
          {/* The iPhone's menu that opens says "Video sichern": that puts it in Photos. */}
          {sharing && ios && !share.late && !saved && (
            <p className={s.stepNote} data-testid="done-photos-hint">
              {t("app.done.photosHint")}
            </p>
          )}
          {/* No share sheet for this one: a download goes to Files. */}
          {ios && !sharing && (
            <p className={s.stepNote} data-testid="done-files-hint">
              {t("app.done.filesHint")}
            </p>
          )}
          <div className={s.status} role="status">
            {/* The file came in after the tap counted no more: the share
                sheet didn't open, the next tap opens it. */}
            {sharing && share.late && (
              <p className={s.stepNote} data-testid="done-share-again">
                {t(ios ? "app.done.tapAgainSave" : "app.done.tapAgain")}
              </p>
            )}
            {shareFailed && (
              <p className={s.stepNote} data-testid="done-share-failed">
                {t(ios ? "app.preview.saveFailed" : "app.done.shareFailed")}
              </p>
            )}
          </div>
          {/* The other formats, and beside Android's share sheet the plain download. */}
          {listed.map((d) => (
            <a
              key={d.format}
              className={cx(buttonClass("tint", "md"), s.file, PRESS)}
              href={mediaReady ? downloadHref(job, d.format) : undefined}
              download={job.download_names?.[d.format] ?? true}
              data-testid="done-download"
              data-format={d.format}
            >
              <Icon icon={Download} size={16} />
              {t("app.done.download")}
              <span className={s.meta}>
                {downloadLabel(d.format, d.bytes, job.output_aspect ?? null, t, lang, renderedQuality(job))}
              </span>
            </a>
          ))}
        </Step>
        <Step n={2} title={t("app.done.postText")} done={copied} next={next === 2}>
          <PostText
            key={exportKey}
            job={job}
            text={post}
            onText={setPost}
            copied={copied}
            onCopied={(text) => setCopiedText({ gen, text })}
            next={next === 2}
          />
        </Step>
        <Step n={3} title={t("app.done.post")} next={next === 3}>
          <PlatformRow
            hint={handheld ? t("app.done.hint.app") : hint ? t(hint.key, hint.params) : ""}
            handheld={handheld}
            text={post}
            next={next === 3}
            onTile={onTile}
          />
        </Step>
      </Steps>
    );
  } else if (state === "failed") {
    actions = (
      <>
        <p key="reason" className={s.notice} data-tone="failed" data-testid="preview-reason">
          <Icon icon={TriangleAlert} size={16} />
          <span>{describeError({ code: job.error_code ?? null, params: job.error_params, refunded: job.refunded }, t, { v2: true })}</span>
        </p>
        {/* (no_speech says it in its own words) */}
        {job.refunded && job.error_code !== "no_speech" && (
          <p key="refund" className={s.note} data-testid="preview-refund">
            {t("app.errors.refunded")}
          </p>
        )}
        <Button key="another" size="lg" className={s.act} onClick={() => router.push("/app/new")} data-testid="preview-another">
          {t("app.errors.tryAnotherVideo")}
        </Button>
      </>
    );
  }

  // What a phone's frame leaves room for (preview.module.css --under).
  // While Cleo works on it what it will have once it is ready, and while
  // it exports (no dates then) what it had: the frame keeps its size.
  const running = state === "processing" || state === "finishing";
  const dateLines =
    running && job.edit_until !== undefined
      ? job.has_output
        ? 2
        : 1
      : // ("Wird in 2 Tagen gelöscht. Noch nicht exportiert.": two sentences, on two lines of a phone in some languages)
        dates.reduce((n, d) => n + (d.kind === "gone" && d.never ? 2 : 1), 0);

  return (
    <section
      className={s.root}
      data-testid="preview"
      data-state={state}
      data-dates={dateLines || undefined}
      data-exports={exportsLine?.kind}
      data-messages={messages || undefined}
      data-quality={state === "processing" || qualitiesOf(job).length > 1 || undefined}
      aria-labelledby={TITLE_ID}
    >
      <div ref={watch} className={s.watch} data-shape={wide ? "wide" : "tall"}>
        {state === "done" && !inBar && (
          <div className={s.doneHead} data-testid="done-header">
            <p className={s.doneTitle}>
              <Icon icon={CircleCheck} size={20} />
              {t("app.export.doneTitle")}
            </p>
            <DoneClose />
          </div>
        )}
        <div className={s.media}>{frame}</div>
        <div className={s.info}>
          {titleRow}
          <Dates dates={dates} />
          {actions && <div className={s.acts}>{actions}</div>}
        </div>
        {state === "done" && (
          <div className={s.after}>
            <NextTiles job={job} now={now} opening={reopen.busy} onEditAgain={() => void refineExport()} />
            {reopen.error && (
              <p className={s.error} role="alert" data-testid="preview-error">
                {reopen.error}
              </p>
            )}
            <div className={s.more}>
              <BonusClips job={job} level={2} />
            </div>
            <div className={s.extras}>
              <Tip job={job} />
              <Survey job={job} />
            </div>
          </div>
        )}
      </div>
      {/* Ready, failed or done during the visit (or handed over by the
          editor's export): said once, wherever the focus is (the button
          pressed may still have it). There from the start, so a screen
          reader announces the change. */}
      <p className="sr-only" role="status" data-testid="preview-announce">
        {state === "done" && (finishedHere || handOverSaid) ? t("app.export.doneTitle") : news ? t(news.key, { name: news.name }) : null}
      </p>
      {/* Outside the states: a new poll answer never closes them. */}
      {dialog === "rename" && (
        <RenameDialog
          p={project}
          onClose={() => setDialog(null)}
          onRenamed={(title) => setJob({ ...latest.current, title })}
        />
      )}
      {dialog === "delete" && (
        <DeleteDialog p={project} onClose={() => setDialog(null)} onDeleted={() => router.replace("/app")} />
      )}
    </section>
  );
}
