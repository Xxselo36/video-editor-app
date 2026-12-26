/**
 * The overview's warnings as sentences: what is wrong, and what to do. The
 * codes are the server's (backend/admin_api.py _WARNING_LEVELS, the details
 * of access_config backend/access.py CONFIG_PROBLEMS); one without words
 * here still says its name. What a sentence claims depends on the switches:
 * a limit nobody enforces yet stops nobody.
 */
import { plural } from "@/lib/i18n/plural";
import type { DashLang } from "./entry";
import { usd, usdRound } from "./format";
import { en, SAY, type AdminKey, type Say } from "./messages";
import type { Overview, Warning } from "./types";

export type ShownWarning = { id: string; level: "danger" | "warn"; title: string; body: string };

/** Is there a message under this name? (A code or detail comes from the server.) */
const known = (key: string): key is AdminKey => Object.prototype.hasOwnProperty.call(en, key);

/** One warning in words; null for one another already covers. */
function words(w: Warning, o: Overview, t: Say, lang: DashLang): { title: string; body: string } | null {
  const count = w.count ?? 0;
  const guardOn = o.guard?.mode === "on";
  const counted = (key: "w.user_at_limit" | "w.user_near_limit" | "w.shadow_refusals", n: number) =>
    t(plural<AdminKey>(lang, n, { one: `${key}.one`, other: `${key}.other` }), { count: n });
  switch (w.code) {
    case "spend_cap": {
      if (!guardOn) return { title: t("w.spend_cap.cap"), body: t("w.spend_cap.cap.body") };
      const all = o.guard?.breaker.state === "all";
      return { title: t("w.spend_cap.brake"), body: t(all ? "w.spend_cap.brake.all" : "w.spend_cap.brake.uploads") };
    }
    case "spend_high": {
      // Past the limit itself, the warning before it says nothing more.
      if (o.warnings.some((x) => x.code === "spend_cap")) return null;
      const spent = o.costs?.last_24h.providers;
      const first = spent === undefined ? t("w.spend_high.noSum") : t("w.spend_high.sum", { amount: usd(spent, lang) });
      return { title: t("w.spend_high"), body: t("w.spend_high.body", { first }) };
    }
    case "modal_half":
    case "modal_high": {
      const month = o.costs?.modal_month;
      const first = month ? t("w.modal.sum", { amount: usd(month.usd, lang), level: usdRound(month.limit_usd, lang) }) : "";
      return { title: t(`w.${w.code}`), body: t("w.modal.body", { first }).trim() };
    }
    case "access_config": {
      // (Without a name for the problem: "other", ours.)
      const key = `w.access_config.${w.detail ?? "other"}`;
      return { title: t("w.access_config"), body: known(key) ? t(key) : t("w.access_config.otherNamed", { detail: w.detail ?? "" }) };
    }
    case "user_at_limit":
      return { title: counted("w.user_at_limit", count), body: t(guardOn ? "w.user_at_limit.body" : "w.user_at_limit.idle") };
    case "user_near_limit": {
      // The server counts the accounts at a limit here too.
      const near = count - (o.guard?.users_at_limit ?? 0);
      if (near <= 0) return null;
      return { title: counted("w.user_near_limit", near), body: t(guardOn ? "w.user_near_limit.body" : "w.user_near_limit.idle") };
    }
    // The contracts have a section of their own, at the top of the page.
    case "contract_cases":
      return null;
    case "identity_lookup_failing":
      return {
        title: t("w.identity_lookup_failing"),
        body: t(
          plural<AdminKey>(lang, count, { one: "w.identity_lookup_failing.one", other: "w.identity_lookup_failing.other" }),
          { count },
        ),
      };
    case "shadow_refusals": {
      const parts = (o.access?.shadow_by_code_24h ?? []).map(({ code, count: n }) => {
        const key = `refusal.${code}`;
        return t("refusal.times", { count: n, what: known(key) ? t(key) : code });
      });
      const guard = o.guard?.shadow_refusals_24h ?? 0;
      if (guard > 0) parts.push(t("refusal.times", { count: guard, what: t("refusal.guard") }));
      return {
        title: counted("w.shadow_refusals", count),
        body: t("w.shadow_refusals.body", { list: parts.length ? `: ${parts.join(", ")}` : "" }),
      };
    }
  }
  const [title, body] = [`w.${w.code}`, `w.${w.code}.body`];
  if (known(title) && known(body)) return { title: t(title), body: t(body) };
  return { title: t("w.unknown", { code: w.code }), body: t("w.unknown.body") };
}

/** The warnings to show, in the server's order (danger first), and a last
 *  one of our own when a part of the overview is missing. */
export function shownWarnings(o: Overview, lang: DashLang): ShownWarning[] {
  const t = SAY[lang];
  const out: ShownWarning[] = [];
  for (const w of o.warnings) {
    const said = words(w, o, t, lang);
    if (said) out.push({ id: w.code, level: w.level === "danger" ? "danger" : "warn", ...said });
  }
  if (o.unavailable.length) {
    const names = o.unavailable.map((name) => {
      const key = `block.${name}`;
      return known(key) ? t(key) : name;
    });
    out.push({ id: "partial", level: "warn", title: t("w.partial"), body: t("w.partial.body", { list: names.join(", ") }) });
  }
  return out;
}

/** The switches while they aren't all on: what the roll-out still waits
 *  for (the dot with the switch before it: a line doesn't start with one).
 *  null once access and the cost brake are both on. */
export function switchLine(o: Overview, lang: DashLang): string | null {
  const t = SAY[lang];
  if (!o.switches) return null;
  const { access_gate: gate, cost_guard: guard } = o.switches;
  if (gate === "on" && guard === "on") return null;
  const state = (s: typeof gate) => t(s ? `switch.${s}` : "switch.unknown");
  return [
    o.identity ? t(`signIn.${o.identity.source}`) : null,
    t("switch.gate", { state: state(gate) }),
    t("switch.guard", { state: state(guard) }),
  ]
    .filter(Boolean)
    .join("\u00a0· ");
}
