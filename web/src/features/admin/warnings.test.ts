import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import type { DashLang } from "./entry";
import { de, en } from "./messages";
import type { Overview, Warning } from "./types";
import { shownWarnings, switchLine } from "./warnings";

/** An overview as the server sends one with nothing to say. */
const overview = (over: Partial<Overview> = {}): Overview => ({
  as_of: "2026-12-22T13:32:00Z",
  switches: { auth: "clerk", access_gate: "on", cost_guard: "on", billing: "off" },
  identity: { source: "clerk", owner_configured: true, lookup_failures_1h: 0 },
  costs: null,
  guard: {
    mode: "on",
    breaker: { state: "open", usd_24h: 4.1, level_usd: 100 },
    users_over_half: 0,
    users_at_limit: 0,
    shadow_refusals_24h: 0,
  },
  access: { gate: "on", shadow_refusals_24h: 0, shadow_by_code_24h: [] },
  jobs: { running: 0, queued: 0, failed_24h: 0, ours_24h: 0 },
  beta: { active: 0, pending: 0 },
  users: { total: 0, with_access: 0 },
  revenue: { enabled: false, reason: "billing_off" },
  warnings: [],
  unavailable: [],
  ...over,
});
const day = (providers: number) => ({ providers, railway_est: 0, owner: 0, tests: 0 });
const said = (w: Warning, over: Partial<Overview> = {}, lang: DashLang = "de") => shownWarnings(overview({ warnings: [w], ...over }), lang);

const backend = (file: string) => readFileSync(new URL(`../../../../backend/${file}`, import.meta.url), "utf8");
/** The string keys of a dict in a Python file. */
const keysOf = (file: string, name: string): string[] => {
  const body = new RegExp(`^${name}\\b[^=]*= \\{\\n([\\s\\S]*?)^\\}`, "m").exec(backend(file))?.[1] ?? "";
  return [...body.matchAll(/^\s+"([a-z_]+)":|, *"([a-z_]+)":|",\s*"([a-z_]+)":/gm)].map((m) => m[1] ?? m[2] ?? m[3]);
};
const CODES = [...new Set([...(/_WARNING_LEVELS[^{]*\{([\s\S]*?)\n\}/.exec(backend("admin_api.py"))?.[1] ?? "").matchAll(/"([a-z_]+)": "(?:danger|warn)"/g)].map((m) => m[1]))];

describe("every warning the server can send", () => {
  it("is one of these", () => {
    // (Read from backend/admin_api.py, so a new one fails here first.)
    expect(CODES).toEqual([
      "status_error", "spend_cap", "breaker_open", "analyses_failing", "access_config", "groq_key", "modal_high", "backup_stale",
      "cleanup_failing",
      "groq_low", "ears_failed", "modal_half", "spend_high", "anthropic_key", "user_at_limit", "user_near_limit", "identity_lookup_failing", "shadow_refusals", "guard_off",
      "contract_cases",
    ]);
  });

  it("has a title and a sentence in German and English, whatever the switches", () => {
    for (const lang of ["de", "en"] as const)
      for (const code of CODES.filter((c) => c !== "contract_cases"))
        for (const mode of ["on", "shadow", "off", null] as const) {
          const guard = { ...overview().guard!, mode };
          const [w, ...more] = said({ code, level: "warn", count: 2 }, { guard }, lang);
          expect(more, code).toEqual([]);
          expect(w.id).toBe(code);
          expect(w.title.length, code).toBeGreaterThan(5);
          expect(w.body.length, code).toBeGreaterThan(30);
          expect(`${w.title} ${w.body}`, code).not.toMatch(/[{}]|undefined|NaN|null/);
          expect(w.title, code).not.toContain(code);
        }
  });

  it("says what is wrong with the access settings, for every problem the server names", () => {
    const problems = keysOf("access.py", "CONFIG_PROBLEMS");
    expect(problems).toEqual(["gate_invalid", "owner_invalid", "claim_until_invalid", "auth_off", "identity_unavailable", "identity_refused"]);
    const other = said({ code: "access_config", level: "danger" })[0].body;
    for (const detail of problems) {
      const { body } = said({ code: "access_config", level: "danger", detail })[0];
      expect(body, detail).not.toBe(other);
      expect(body, detail).not.toContain(detail);
      expect(body, detail).toMatch(/CLE(O|RK)_[A-Z_]+/);
    }
    expect(said({ code: "access_config", level: "danger", detail: "brand_new" })[0].body).toContain("(brand_new)");
    expect(other).toBe(de["w.access_config.other"]);
  });

  it("leaves the contracts to their own section", () => {
    expect(said({ code: "contract_cases", level: "warn", count: 2 })).toEqual([]);
  });

  it("still says something about one this page doesn't know", () => {
    expect(said({ code: "brand_new", level: "danger" })).toEqual([
      { id: "brand_new", level: "danger", title: "Neue Warnung: brand_new", body: de["w.unknown.body"] },
    ]);
    expect(said({ code: "brand_new", level: "loud" as "warn" }, {}, "en")[0]).toMatchObject({ level: "warn", title: "New warning: brand_new" });
    // A name every object has is no message of ours.
    expect(said({ code: "constructor", level: "warn" })[0].title).toBe("Neue Warnung: constructor");
  });
});

describe("what a warning claims", () => {
  it("counts accounts near a limit without those at it", () => {
    const guard = (over_half: number, at: number) => ({ guard: { ...overview().guard!, users_over_half: over_half, users_at_limit: at } });
    expect(said({ code: "user_near_limit", level: "warn", count: 3 }, guard(3, 1))[0].title).toBe("2 Konten über der Hälfte ihres Kostenlimits");
    expect(said({ code: "user_near_limit", level: "warn", count: 2 }, guard(2, 1))[0].title).toBe("1 Konto über der Hälfte seines Kostenlimits");
    // All of them are at it: the other warning says so.
    expect(said({ code: "user_near_limit", level: "warn", count: 1 }, guard(1, 1))).toEqual([]);
  });

  it("stops nobody while the cost brake isn't on", () => {
    const off = { guard: { ...overview().guard!, mode: "shadow" as const } };
    expect(said({ code: "user_at_limit", level: "warn", count: 1 })[0].body).toBe(de["w.user_at_limit.body"]);
    expect(said({ code: "user_at_limit", level: "warn", count: 1 }, off)[0].body).toBe(de["w.user_at_limit.idle"]);
    expect(said({ code: "user_near_limit", level: "warn", count: 1 }, off)[0].body).toBe(de["w.user_near_limit.idle"]);
  });

  it("tells the emergency brake from the old daily limit, which holds the owner too", () => {
    const pulled = (state: "uploads" | "all") => ({ guard: { ...overview().guard!, breaker: { state, usd_24h: 120, level_usd: 100 } } });
    expect(said({ code: "spend_cap", level: "danger" }, pulled("uploads"))[0]).toMatchObject({ title: de["w.spend_cap.brake"], body: de["w.spend_cap.brake.uploads"] });
    expect(said({ code: "spend_cap", level: "danger" }, pulled("all"))[0].body).toBe(de["w.spend_cap.brake.all"]);
    const off = { guard: { ...overview().guard!, mode: "off" as const } };
    expect(said({ code: "spend_cap", level: "danger" }, off)[0]).toMatchObject({ title: de["w.spend_cap.cap"], body: de["w.spend_cap.cap.body"] });
    expect(said({ code: "spend_cap", level: "danger" }, { guard: null })[0].title).toBe(de["w.spend_cap.cap"]);
  });

  it("names what the last 24 hours cost, and only once when the limit itself is reached", () => {
    const costs = { today: day(1), last_24h: day(49.19), last_7d: day(60), last_30d: day(90), by_stage_30d: [], daily: [], ledger_since: null };
    expect(said({ code: "spend_high", level: "warn" }, { costs }, "en")[0].body).toContain("The last 24 hours cost $49.19, more than your warning limit.");
    expect(said({ code: "spend_high", level: "warn" })[0].body).toContain(de["w.spend_high.noSum"]);
    const both: Warning[] = [{ code: "spend_cap", level: "danger" }, { code: "spend_high", level: "warn" }];
    expect(shownWarnings(overview({ warnings: both, costs }), "de").map((w) => w.id)).toEqual(["spend_cap"]);
  });

  it("says how much of Modal's month is used, what happens at the limit and how to raise it", () => {
    const costs = { today: day(1), last_24h: day(1), last_7d: day(9), last_30d: day(40), by_stage_30d: [], daily: [], ledger_since: null, modal_month: { usd: 34.2, limit_usd: 42.5 } };
    const [high] = said({ code: "modal_high", level: "danger" }, { costs }, "en");
    expect(high).toMatchObject({ level: "danger", title: en["w.modal_high"] });
    expect(high.body).toMatch(/^About \$34\.20 of \$42\.50 since the 1st, by our own estimate \(rather too high than too low\)\. .*Modal stops all work.*modal\.com\/settings\/usage.*CLEO_MODAL_LIMIT_USD/);
    const [half] = said({ code: "modal_half", level: "warn" }, { costs }).map((w) => w.body);
    expect(half).toMatch(/^Seit dem 1\. etwa 34,20.\$ von 42,50.\$, von uns geschätzt \(eher zu hoch als zu niedrig\)\. .*stoppt Modal alles.*modal\.com\/settings\/usage.*CLEO_MODAL_LIMIT_USD/);
    // (The costs couldn't be read: what to do is said all the same.)
    expect(said({ code: "modal_half", level: "warn" }, {}, "en")[0].body).toMatch(/^Once it is reached/);
  });

  it("lists what the trial run would have refused", () => {
    const w: Warning = { code: "shadow_refusals", level: "warn", count: 6 };
    const access = { gate: "shadow" as const, shadow_refusals_24h: 5, shadow_by_code_24h: [{ code: "no_access", count: 4 }, { code: "brand_new", count: 1 }] };
    const guard = { ...overview().guard!, mode: "shadow" as const, shadow_refusals_24h: 1 };
    const [one] = said(w, { access, guard });
    expect(one.title).toBe("Im Probelauf 6-mal abgelehnt");
    expect(one.body).toContain("getroffen hätte: 4 × kein Zugang, 1 × brand_new, 1 × Kostenbremse.");
    expect(said({ ...w, count: 1 }, { access: null })[0]).toMatchObject({ title: "Im Probelauf 1-mal abgelehnt" });
  });

  it("keeps the server's order, and adds one of its own for what is missing", () => {
    const shown = shownWarnings(overview({ warnings: [{ code: "groq_key", level: "danger" }, { code: "guard_off", level: "warn" }], unavailable: ["costs", "beta", "brand_new"] }), "de");
    expect(shown.map((w) => [w.id, w.level])).toEqual([["groq_key", "danger"], ["guard_off", "warn"], ["partial", "warn"]]);
    expect(shown[2].body).toContain("Gerade fehlt: Kosten, Beta-Liste, brand_new.");
  });

  it("is quiet when there is nothing to say", () => {
    expect(shownWarnings(overview(), "de")).toEqual([]);
  });
});

describe("the switches of the roll-out", () => {
  it("are named until both are on", () => {
    expect(switchLine(overview(), "de")).toBeNull();
    const switches = { auth: "clerk" as const, access_gate: "shadow" as const, cost_guard: "off" as const, billing: "off" };
    expect(switchLine(overview({ switches }), "de")).toBe("Anmeldung: Clerk\u00a0· Zugang nur für Freigeschaltete: Probelauf\u00a0· Kostenbremse: aus");
    expect(switchLine(overview({ switches: { ...switches, access_gate: null, cost_guard: "on" }, identity: null }), "en")).toBe(
      "Access only with approval: unknown\u00a0· Cost brake: on",
    );
    expect(switchLine(overview({ switches: null }), "en")).toBeNull();
    expect(en["switch.shadow"]).toBe("trial run");
  });
});
