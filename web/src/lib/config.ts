/**
 * The deployment's settings from GET /config (UX5): upload limits,
 * formats, caption presets, billing, incident banner. Replaces the
 * NEXT_PUBLIC_MAX_* build variables: the backend's own limits apply
 * without a rebuild.
 *
 * Cached for this page (a minute, like the answer's Cache-Control) and
 * in localStorage (the last known answer, used at once on the next
 * visit). Until an answer is there, DEFAULT_CONFIG — the backend's
 * defaults — applies; the server checks again anyway.
 */
import { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";

export type Limits = {
  max_upload_bytes: number;
  /** null: no length cap. The cap of every source outside `light`, and
   *  of every one whose picture isn't known. */
  max_seconds: number | null;
  min_seconds: number;
  /** The length cap by the source's format (backend/length_cap.py, web
   *  launch P1): a source whose short side is at most max_short_side px
   *  and whose average frame rate, rounded to a whole number, is at most
   *  max_fps has max_seconds (null: no cap) instead. (POST /jobs judges a
   *  bursty VFR source — a screen recording averaging 28 fps on a 90 Hz
   *  grid — by the rate its mezz keeps, which the browser can't read: it
   *  can find heavy what the average called light, never the other
   *  way.) Missing from a backend from before it: one cap for all
   *  (lib/uploadLimits lengthCap). */
  light?: LightRule;
  /** The largest picture taken, whatever the length: pixels a frame and a
   *  second (the average frame rate). Missing from a server from before
   *  the rule: it isn't checked here. */
  picture?: { max_pixels: number; max_pixels_per_second: number };
  /** Where minutes count, an upload is charged at least this many seconds
   *  (0: just its length). Missing from a server from before the rule. */
  min_charge_seconds?: number;
};

export type LightRule = { max_seconds: number | null; max_short_side: number; max_fps: number };

export type AppConfig = {
  limits: Limits;
  formats: string[];
  caption_presets: { id: string; name_key: string; status: string; scripts: string[] | null }[];
  /** The v2 caption styles the start screen offers and POST /jobs
   *  takes ("none" included). Missing from an older backend: all twelve
   *  (features/start/choices.ts). */
  caption_styles_live?: string[];
  spoken_languages: string[];
  /** How often a video can be exported; null: no limit (accounts off, or
   *  it is switched off). Whether it holds for this viewer and what is
   *  left: exports_limit and exports_left of GET /jobs/{id}. */
  exports_per_video?: number | null;
  /** The storage rule: days a project can be edited after its upload, and
   *  days its finished video stays after the last export. null (or missing
   *  from a server from before it): the rule is off (lib/storageRule). */
  storage?: { edit_days: number; keep_days: number } | null;
  billing: { enabled: boolean };
  incident: { key: string; severity: string } | null;
};

/** backend/main.py's defaults (CLEO_MAX_UPLOAD_GB=10 with multipart
 *  uploads, CLEO_MAX_MINUTES=30, CLEO_MIN_SECONDS=3). */
export const DEFAULT_LIMITS: Limits = { max_upload_bytes: 10e9, max_seconds: 30 * 60, min_seconds: 3 };

export const DEFAULT_CONFIG: AppConfig = {
  limits: DEFAULT_LIMITS,
  formats: ["9:16", "1:1", "16:9"],
  caption_presets: [],
  spoken_languages: ["auto"],
  billing: { enabled: false },
  incident: null,
};

const STORAGE_KEY = "cleocuts.config.v1";
const TTL_MS = 60_000;

let cached: { at: number; config: AppConfig } | null = null;
let inflight: Promise<AppConfig> | null = null;

function isConfig(v: unknown): v is AppConfig {
  const c = v as AppConfig | null;
  return Boolean(c && typeof c === "object" && c.limits && typeof c.limits.max_upload_bytes === "number");
}

/** The last known config without waiting (this page's, else the stored
 *  one, else the defaults). */
export function currentConfig(): AppConfig {
  if (cached) return cached.config;
  if (typeof window !== "undefined") {
    try {
      const v = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? "null");
      if (isConfig(v)) return v;
    } catch {
      /* storage blocked / junk */
    }
  }
  return DEFAULT_CONFIG;
}

/** GET /config (cached a minute); the last known config if the backend
 *  doesn't answer within `timeoutMs`. Never throws. */
export async function getConfig(timeoutMs = 4000): Promise<AppConfig> {
  if (cached && Date.now() - cached.at < TTL_MS) return cached.config;
  if (!inflight) {
    inflight = (async () => {
      try {
        const r = await apiFetch("/config");
        if (!r.ok) return currentConfig();
        const v: unknown = await r.json();
        if (!isConfig(v)) return currentConfig();
        cached = { at: Date.now(), config: v };
        try {
          localStorage.setItem(STORAGE_KEY, JSON.stringify(v));
        } catch {
          /* quota / blocked */
        }
        return v;
      } catch {
        return currentConfig();
      } finally {
        inflight = null;
      }
    })();
  }
  const timeout = new Promise<AppConfig>((resolve) => setTimeout(() => resolve(currentConfig()), timeoutMs));
  return Promise.race([inflight, timeout]);
}

/** The config for a component: the last known one at once, refreshed. */
export function useConfig(): AppConfig {
  const [config, setConfig] = useState<AppConfig>(DEFAULT_CONFIG);
  useEffect(() => {
    let alive = true;
    // Deliberately after mount: the server render has no storage.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setConfig(currentConfig());
    void getConfig().then((c) => {
      if (alive) setConfig(c);
    });
    return () => {
      alive = false;
    };
  }, []);
  return config;
}

/** For tests: forget the cached answer. */
export function _resetConfigCache(): void {
  cached = null;
  inflight = null;
}
