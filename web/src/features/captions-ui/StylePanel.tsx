"use client";
/**
 * The Style tab of the v2 editor with live captions (UT5; PLAN_TECH UT5
 * StylePanel / PresetGrid / PresetTile / StyleControls, DF mock
 * Desktop-Stil / Handy-Stil).
 *
 * - Tiles: a static snapshot per style, drawn once by the caption engine
 *   over the video's current frame with the transcript's own first words
 *   (so in its script), cropped to the caption band (./snapshot.ts, shared
 *   with the start screen). A tile draws (and loads its font) only when it
 *   scrolls into view. Static like the approved mock: no tile animates.
 * - "Recommended for your video" on top (server: script, words per
 *   second, format), then all other live styles in five sections by what
 *   the caption is for (lib/captions PRESET_GROUPS); a style that can't
 *   caption the transcript's script is greyed with the reason. "Off".
 * - "Customize", collapsed: size, position, words per caption, case (as
 *   written, capitals, lower case),
 *   text and highlight colour (each style's own swatch first, then its
 *   set: ./swatches.ts), animation (how the page comes in: None, Pop,
 *   Fade, Rise, Bounce, Stomp; on a word-by-word style how each word
 *   comes in: None, Pop, Fade, Typing; the style's own one is pressed),
 *   sync offset, button zones;
 *   "Reset to the style's look". Every change is one doc step (undo,
 *   autosave); a slider commits when it is let go.
 */
import { BookmarkPlus, Check, ChevronRight, CaptionsOff, RotateCcw } from "lucide-react";
import { memo, useEffect, useMemo, useRef, useState, type CSSProperties, type RefObject } from "react";
import { useLang, useT, type TFn } from "@/i18n";
import {
  PAGE_ANIMATIONS,
  WORD_ANIMATIONS,
  animationChoice,
  docRules,
  ensureFonts,
  getPreset,
  listPresets,
  ownAnimation,
  resolveStyle,
  ringBounds,
  slotBox,
  CaptionRenderer,
  type AnimationOverride,
  type PresetGroup,
  type PresetId,
  type StyleOverrides,
} from "@/lib/captions";
import { setStyle, type EditDoc } from "@/features/editor/state/doc";
import { useDocStore, type DocState, type DocStore } from "@/features/editor/state/store";
import type { MessageKey } from "@/i18n/messages/en";
import {
  defaultOfStyle,
  loadCaptionDefault,
  sameCaptionStyle,
  saveCaptionDefault,
  type CaptionStyleDefault,
} from "@/features/start/captionDefault";
import { languageInText } from "@/features/start/languages";
import { shownWords, tileOrder, type TileInfo } from "./live";
import { noCaptionsText } from "./noCaptions";
import { drawCaptionSnapshot, sampleWords, type SnapshotEngine } from "./snapshot";
import { highlightFollowsText, setSwatches, styleSwatch, type StyleSwatch } from "./swatches";
import c from "./captions.module.css";

export type StylePanelProps = {
  doc: DocStore;
  apply: (op: (d: EditDoc) => EditDoc) => boolean;
  videoRef: RefObject<HTMLVideoElement | null>;
  presetsLive: string[] | null;
  recommended: string[];
  phone: boolean;
  zones: boolean;
  onZones: (on: boolean) => void;
  readOnly?: boolean;
};

const selStyle = (st: DocState) => st.present.style;
const selWords = (st: DocState) => st.present.words;
const selLang = (st: DocState) => st.present.language;
const selVersion = (st: DocState) => st.present.v;

type PresetInfo = ReturnType<typeof listPresets>[number];
const HAS_BY_RULES = new Map<number, Record<PresetId, PresetInfo>>();
/**
 * What Customize can change per preset in a doc of version `v` (its
 * rules: version 3 gives Minimal, Subtitle Bar and Elegant a highlight
 * row), made once per rule set.
 */
function presetInfo(v: number): Record<PresetId, PresetInfo> {
  const rules = docRules(v);
  let has = HAS_BY_RULES.get(rules);
  if (!has) {
    has = Object.fromEntries(listPresets(undefined, rules).map((p) => [p.id, p])) as Record<PresetId, PresetInfo>;
    HAS_BY_RULES.set(rules, has);
  }
  return has;
}
const ENGINE: SnapshotEngine = { CaptionRenderer, resolveStyle, ensureFonts, ringBounds, slotBox };

const ANIM_KEY: Record<AnimationOverride, MessageKey> = {
  none: "editor.style.animNone",
  pop: "editor.style.animPop",
  fade: "editor.style.animFade",
  rise: "editor.style.animRise",
  bounce: "editor.style.animBounce",
  stomp: "editor.style.animStomp",
  typing: "editor.style.animTyping",
};

const nameKey = (id: PresetId) => `editor.style.preset.${id}` as MessageKey;
const groupKey = (id: PresetGroup) => `editor.style.group.${id}` as MessageKey;

// ── one tile ──────────────────────────────────────────────────────────

type TileProps = {
  info: TileInfo;
  selected: boolean;
  videoRef: RefObject<HTMLVideoElement | null>;
  sample: readonly string[];
  lang: string | undefined;
  /** The doc's version (EditDoc `v`): the rules the tile is drawn with. */
  docVersion: number;
  why: string;
  disabled: boolean;
  onPick: (id: PresetId) => void;
  label: string;
};

const PresetTile = memo(function PresetTile({ info, selected, videoRef, sample, lang, docVersion, why, disabled, onPick, label }: TileProps) {
  const ref = useRef<HTMLCanvasElement>(null);
  const [state, setState] = useState<"idle" | "loading" | "done">("idle");
  useEffect(() => {
    const canvas = ref.current;
    if (!canvas || !info.available) return;
    const ac = new AbortController();
    let drawnWithFrame = false;
    let started = false;
    const draw = async () => {
      started = true;
      const v = videoRef.current;
      const drawn = await drawCaptionSnapshot(
        canvas,
        {
          engine: ENGINE,
          presetId: info.id,
          frame: v,
          frameW: v?.videoWidth ?? 0,
          frameH: v?.videoHeight ?? 0,
          words: sampleWords(sample),
          lang,
          crop: "band",
          docVersion,
        },
        { signal: ac.signal, onFontsLoading: () => setState((s) => (s === "done" ? s : "loading")) },
      );
      if (drawn.withFrame) drawnWithFrame = true;
      if (drawn.ok) setState("done");
    };
    // fonts load only when the tile is (nearly) visible
    const io =
      typeof IntersectionObserver !== "undefined"
        ? new IntersectionObserver(
            (entries) => {
              if (entries.some((e) => e.isIntersecting)) {
                io?.disconnect();
                void draw();
              }
            },
            { rootMargin: "120px" },
          )
        : null;
    if (io) io.observe(canvas);
    else void draw();
    // the video's frame arrives later: draw once more with it
    const v = videoRef.current;
    const again = () => {
      if (started && !drawnWithFrame) void draw();
    };
    v?.addEventListener("loadeddata", again);
    v?.addEventListener("seeked", again);
    return () => {
      ac.abort();
      io?.disconnect();
      v?.removeEventListener("loadeddata", again);
      v?.removeEventListener("seeked", again);
    };
  }, [info.id, info.available, sample, lang, docVersion, videoRef]);
  return (
    <li>
      <button
        type="button"
        className={c.tile}
        aria-pressed={selected}
        disabled={disabled || !info.available}
        title={info.available ? label : why}
        onClick={() => onPick(info.id)}
        data-testid={`ed-tile-${info.id}`}
        data-state={state}
        style={{ width: "100%" }}
      >
        <span className={c.ti}>
          <canvas ref={ref} aria-hidden />
          <span className={c.ring} />
          {state === "loading" && <span className={c.loading} aria-hidden />}
        </span>
        <span className={c.tn}>{label}</span>
        {!info.available && <span className={c.why}>{why}</span>}
      </button>
    </li>
  );
});

// ── Customize ─────────────────────────────────────────────────────────

function Seg<T extends string | number>({
  label,
  value,
  options,
  onPick,
  disabled,
  testId,
  columns,
}: {
  label: string;
  value: T | null;
  /** name: a spoken name when the visible label alone is ambiguous ("Aa" / "aa"); it starts with the label. */
  options: { v: T; label: string; name?: string }[];
  onPick: (v: T) => void;
  disabled?: boolean;
  testId: string;
  /** Choices per line (more than fit side by side wrap into a grid); default: all on one line. */
  columns?: number;
}) {
  return (
    <div className={c.row}>
      <span className={c.rowLabel}>{label}</span>
      <div
        className={columns ? `${c.seg} ${c.segGrid}` : c.seg}
        style={columns ? ({ "--seg-cols": columns } as CSSProperties) : undefined}
        data-cols={columns}
        role="group"
        aria-label={label}
        data-testid={testId}
      >
        {options.map((o) => (
          <button
            key={String(o.v)}
            type="button"
            aria-pressed={value === o.v}
            aria-label={o.name}
            title={o.name}
            disabled={disabled}
            onClick={() => onPick(o.v)}
            style={{ flex: 1 }}
          >
            {o.label}
          </button>
        ))}
      </div>
    </div>
  );
}

/** A range that commits once when let go (one undo step per drag). */
function Slider({
  label,
  value,
  min,
  max,
  step,
  format,
  onCommit,
  disabled,
  testId,
}: {
  label: string;
  value: number;
  min: number;
  max: number;
  step: number;
  format: (v: number) => string;
  onCommit: (v: number) => void;
  disabled?: boolean;
  testId: string;
}) {
  const [draft, setDraft] = useState<number | null>(null);
  const shown = draft ?? value;
  const commit = () => {
    if (draft !== null && draft !== value) onCommit(draft);
    setDraft(null);
  };
  return (
    <label className={c.row}>
      <span className={c.rowLabel}>
        <span>{label}</span>
        <span className={c.rowValue}>{format(shown)}</span>
      </span>
      <input
        type="range"
        className={c.range}
        min={min}
        max={max}
        step={step}
        value={shown}
        disabled={disabled}
        onChange={(e) => setDraft(Number(e.target.value))}
        onPointerUp={commit}
        onKeyUp={commit}
        onBlur={commit}
        data-testid={testId}
      />
    </label>
  );
}

/**
 * A colour row: the style's own colour (or gradient) first, then its set
 * (./swatches.ts). The first swatch removes the override. Under a
 * gradient a note says that a colour replaces it.
 */
function Swatches({
  label,
  value,
  own,
  colors,
  ownName,
  onPick,
  disabled,
  t,
  testId,
}: {
  label: string;
  value: string | undefined;
  own: StyleSwatch;
  /** What the first swatch is called: the style's colour, or (a spoken word that keeps the text's) the text's. */
  ownName: string;
  colors: readonly string[];
  onPick: (v: string | undefined) => void;
  disabled?: boolean;
  t: TFn;
  testId: string;
}) {
  const cur = value?.toUpperCase();
  const noteId = `${testId}-note`;
  return (
    <div className={c.row}>
      <span className={c.rowLabel}>{label}</span>
      <div
        className={c.swatches}
        role="group"
        aria-label={label}
        aria-describedby={own.gradient ? noteId : undefined}
        data-testid={testId}
      >
        <button
          type="button"
          className={c.swatch}
          style={{ background: own.background }}
          aria-pressed={cur === undefined || (!own.gradient && cur === own.color)}
          aria-label={ownName}
          title={ownName}
          disabled={disabled}
          onClick={() => onPick(undefined)}
          data-gradient={own.gradient ? "" : undefined}
        />
        {colors.map((col) => (
          <button
            key={col}
            type="button"
            className={c.swatch}
            style={{ background: col }}
            aria-pressed={cur === col}
            aria-label={col}
            title={col}
            disabled={disabled}
            onClick={() => onPick(col)}
          />
        ))}
      </div>
      {own.gradient && (
        <p id={noteId} className={c.hint} data-testid={noteId}>
          {t("editor.style.gradientNote")}
        </p>
      )}
    </div>
  );
}

// ── the panel ─────────────────────────────────────────────────────────

export default function StylePanel(p: StylePanelProps) {
  const t = useT();
  const ui = useLang();
  const style = useDocStore(p.doc, selStyle);
  const words = useDocStore(p.doc, selWords);
  const lang = useDocStore(p.doc, selLang) ?? undefined;
  const docVersion = docRules(useDocStore(p.doc, selVersion));
  const [open, setOpen] = useState(false);
  // the transcript's first words, for the tiles (stable while the first words stay)
  const first = useMemo(() => shownWords(words).slice(0, 2).map((w) => w.text), [words]);
  const sampleKey = first.join(" ");
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const sample = useMemo(() => first, [sampleKey]);
  const tiles = useMemo(
    () => tileOrder(p.presetsLive, p.recommended, lang, docVersion),
    [p.presetsLive, p.recommended, lang, docVersion],
  );
  const current = style.presetId;
  const o = (style.overrides ?? {}) as StyleOverrides;
  const why = t("editor.style.unavailable", { lang: lang ? languageInText(lang, ui) : "" });
  const off = current === "none";
  const preset = !off ? getPreset((current as PresetId) ?? "power", docVersion) : null;

  const pick = (id: PresetId | "none") => {
    p.apply((d) => setStyle(d, { presetId: id, overrides: d.style.overrides ?? {} }));
  };
  const setO = (patch: Partial<Record<keyof StyleOverrides, unknown>>) => {
    p.apply((d) => {
      const next: Record<string, unknown> = { ...(d.style.overrides ?? {}) };
      for (const [k, v] of Object.entries(patch)) {
        if (v === undefined) delete next[k];
        else next[k] = v;
      }
      return setStyle(d, { presetId: d.style.presetId, overrides: next });
    });
  };
  const resetStyle = () => {
    p.apply((d) => {
      const cur = (d.style.overrides ?? {}) as StyleOverrides;
      return setStyle(d, { presetId: d.style.presetId, overrides: cur.captions ? { captions: cur.captions } : {} });
    });
  };

  const tile = (info: TileInfo) => (
    <PresetTile
      key={info.id}
      info={info}
      selected={current === info.id}
      videoRef={p.videoRef}
      sample={sample}
      lang={lang}
      docVersion={docVersion}
      why={why}
      disabled={!!p.readOnly}
      onPick={pick}
      label={t(nameKey(info.id))}
    />
  );

  const posValue = o.y === undefined ? "bottom" : o.y < 0.35 ? "top" : o.y < 0.6 ? "middle" : "bottom";
  const resolved = resolveStyle(off ? "power" : current, o, undefined, { docVersion });
  const hasHighlight = !off && presetInfo(docVersion)[current as PresetId]?.hasHighlight;
  const ownText = styleSwatch(preset, "text");
  const ownHighlight = styleSwatch(preset, "highlight", o.textColor);
  // the animation row: how the page comes in, or on a word-by-word style how each word does
  const wordByWord = preset?.reveal === "word";
  const animOptions = wordByWord ? WORD_ANIMATIONS : PAGE_ANIMATIONS;
  const ownAnim = preset ? ownAnimation(preset) : null;
  const animValue = animationChoice(o.animation, wordByWord) ?? ownAnim;
  const swatchId = (off ? "power" : current) as PresetId;
  const hasOverrides = Object.keys(o).some((k) => k !== "captions");

  const panel = { className: `${c.panel} ${p.phone ? c.phone : ""}`, "data-testid": "ed-style", "data-live": "1" };
  // No style can caption this language: that, and no tiles nobody could pick.
  const none = noCaptionsText(lang, t, ui);
  if (none) {
    return (
      <div {...panel}>
        <p className={c.none} data-testid="ed-style-none-for">
          {none}
        </p>
      </div>
    );
  }

  return (
    <div {...panel}>
      {tiles.recommended.length > 0 && (
        <section aria-labelledby="ed-style-g-recommended">
          <h3 id="ed-style-g-recommended" className={c.label}>
            {t("editor.style.recommended")}
          </h3>
          <ul className={c.grid} data-testid="ed-style-recommended">
            {tiles.recommended.map(tile)}
          </ul>
        </section>
      )}
      <div className={c.groups} data-testid="ed-style-all">
        {tiles.groups.map((g) => (
          <section key={g.id} aria-labelledby={`ed-style-g-${g.id}`} data-testid={`ed-style-group-${g.id}`}>
            <h3 id={`ed-style-g-${g.id}`} className={c.label}>
              {t(groupKey(g.id))}
            </h3>
            <ul className={c.grid}>{g.tiles.map(tile)}</ul>
          </section>
        ))}
      </div>
      <button
        type="button"
        className={c.off}
        aria-pressed={off}
        disabled={p.readOnly}
        onClick={() => pick("none")}
        data-testid="ed-tile-none"
      >
        <CaptionsOff size={16} strokeWidth={1.75} aria-hidden />
        <span>{t("editor.style.off")}</span>
      </button>
      <div className={c.sep} />
      <button
        type="button"
        className={c.disclosure}
        aria-expanded={open}
        aria-controls="ed-style-customize"
        onClick={() => setOpen(!open)}
        data-testid="ed-style-customize"
      >
        <span>{t("editor.style.customize")}</span>
        <ChevronRight size={16} strokeWidth={1.75} aria-hidden className={c.chev} />
      </button>
      {open && (
        <div id="ed-style-customize" className={c.controls}>
          <Slider
            label={t("editor.style.size")}
            value={Math.round((o.sizeScale ?? 1) * 100)}
            min={60}
            max={160}
            step={5}
            format={(v) => `${v} %`}
            onCommit={(v) => setO({ sizeScale: v === 100 ? undefined : v / 100 })}
            disabled={off || p.readOnly}
            testId="ed-style-size"
          />
          <Seg
            label={t("editor.style.position")}
            value={posValue}
            options={[
              { v: "top", label: t("editor.style.top") },
              { v: "middle", label: t("editor.style.middle") },
              { v: "bottom", label: t("editor.style.bottom") },
            ]}
            onPick={(v) => setO({ y: v === "top" ? 0.25 : v === "middle" ? 0.5 : undefined })}
            disabled={off || p.readOnly}
            testId="ed-style-position"
          />
          <Seg
            label={t("editor.style.words")}
            value={o.wordsPerPage ?? "auto"}
            options={[
              { v: 1, label: "1" },
              { v: 2, label: "2" },
              { v: 3, label: "3" },
              { v: "auto", label: t("editor.style.auto") },
            ]}
            onPick={(v) => setO({ wordsPerPage: v === "auto" ? undefined : v })}
            disabled={off || p.readOnly}
            testId="ed-style-words"
          />
          <Seg
            label={t("editor.style.case")}
            value={resolved?.font.case ?? "none"}
            options={[
              { v: "none", label: "Aa", name: t("editor.style.caseNone") },
              { v: "upper", label: "AA", name: t("editor.style.caseUpper") },
              { v: "lower", label: "aa", name: t("editor.style.caseLower") },
            ]}
            onPick={(v) => setO({ case: preset && preset.font.case === v ? undefined : v })}
            disabled={off || p.readOnly}
            testId="ed-style-case"
          />
          <Swatches
            label={t("editor.style.textColor")}
            value={o.textColor}
            own={ownText}
            ownName={t("editor.style.colorStyle")}
            colors={setSwatches(swatchId, "text", ownText)}
            onPick={(v) => setO({ textColor: v })}
            disabled={off || p.readOnly}
            t={t}
            testId="ed-style-text-color"
          />
          {hasHighlight && (
            <Swatches
              label={t("editor.style.highlightColor")}
              value={o.highlightColor}
              own={ownHighlight}
              ownName={t(highlightFollowsText(preset) ? "editor.style.colorSameAsText" : "editor.style.colorStyle")}
              colors={setSwatches(swatchId, "highlight", ownHighlight)}
              onPick={(v) => setO({ highlightColor: v })}
              disabled={off || p.readOnly}
              t={t}
              testId="ed-style-highlight-color"
            />
          )}
          <Seg<AnimationOverride>
            label={t("editor.style.animation")}
            value={animValue}
            options={animOptions.map((v) => ({ v, label: t(ANIM_KEY[v]) }))}
            onPick={(v) => setO({ animation: v === ownAnim ? undefined : v })}
            disabled={off || p.readOnly}
            testId="ed-style-animation"
            columns={animOptions.length > 4 ? 3 : animOptions.length}
          />
          <Slider
            label={t("editor.style.sync")}
            value={o.offsetMs ?? 0}
            min={-300}
            max={300}
            step={50}
            format={(v) => `${v > 0 ? "+" : ""}${v} ms`}
            onCommit={(v) => setO({ offsetMs: v === 0 ? undefined : v })}
            disabled={off || p.readOnly}
            testId="ed-style-sync"
          />
          <label className={c.check}>
            <input type="checkbox" checked={p.zones} onChange={(e) => p.onZones(e.target.checked)} data-testid="ed-style-zones" />
            <span>{t("editor.style.zones")}</span>
          </label>
        </div>
      )}
      <div className={c.actions} data-testid="ed-style-actions">
        <button
          type="button"
          className={c.reset}
          disabled={!hasOverrides || p.readOnly}
          title={t("editor.style.resetTip")}
          onClick={resetStyle}
          data-testid="ed-style-reset"
        >
          <RotateCcw size={14} strokeWidth={1.75} aria-hidden />
          {t("editor.style.reset")}
        </button>
        <SaveDefault style={style} />
      </div>
    </div>
  );
}

/**
 * "Save as default": this preset and look for new videos (the v2 start
 * screen sends it; start/captionDefault.ts). A caption's own position /
 * size stays with this video. Shows "Saved as default" while the style
 * is the saved one.
 */
function SaveDefault({ style }: { style: EditDoc["style"] }) {
  const t = useT();
  // undefined: not read yet
  const [saved, setSaved] = useState<CaptionStyleDefault | null | undefined>(undefined);
  const [busy, setBusy] = useState(false);
  const [failedFor, setFailedFor] = useState<string | null>(null);
  useEffect(() => {
    let alive = true;
    void loadCaptionDefault().then((d) => {
      if (alive) setSaved(d);
    });
    return () => {
      alive = false;
    };
  }, []);
  const current = defaultOfStyle(style);
  const key = JSON.stringify(current);
  const same = saved !== undefined && sameCaptionStyle(saved, current);
  const save = async () => {
    setBusy(true);
    const ok = await saveCaptionDefault(current);
    setBusy(false);
    if (ok) {
      setSaved(current);
      setFailedFor(null);
    } else setFailedFor(key);
  };
  return (
    <>
      <button
        type="button"
        className={c.reset}
        disabled={same || busy}
        title={t("editor.style.saveDefaultTip")}
        onClick={() => void save()}
        data-testid="ed-style-save-default"
        data-state={same ? "saved" : busy ? "saving" : "idle"}
      >
        {same ? <Check size={14} strokeWidth={1.75} aria-hidden /> : <BookmarkPlus size={14} strokeWidth={1.75} aria-hidden />}
        {t(same ? "editor.style.savedDefault" : "editor.style.saveDefault")}
      </button>
      {failedFor === key && (
        <p className={c.note} role="alert" data-testid="ed-style-save-default-failed">
          {t("editor.style.saveDefaultFailed")}
        </p>
      )}
    </>
  );
}
