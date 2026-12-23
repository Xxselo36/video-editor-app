/**
 * What the pages do when the server says no to an order or a change
 * (backend/orders_api.py, change_api.py: their docstrings name every code).
 */
import { ACCOUNT_PATH } from "@/lib/paths";
import { outcomeUnknown, Refusal, refusedWith } from "@/lib/selling/ask";
import { BLOCKED, type Blocked, type TickKey } from "@/lib/selling/types";
import type { OrderKey } from "./messages";

/** What stands there instead of the order page. */
export type Instead =
  /** Billing is off: there is no such page. */
  | { kind: "off" }
  /** Nothing to read here: on to another page. */
  | { kind: "go"; to: string }
  | { kind: "haveOne" }
  /** Nothing is sold right now, whatever the reason. */
  | { kind: "closed" }
  | { kind: "pause"; until: string }
  | { kind: "blocked"; reason: Blocked }
  /** It couldn't be loaded. */
  | { kind: "failed"; error: unknown };

const isBlocked = (reason: unknown): reason is Blocked => BLOCKED.includes(reason as Blocked);

/** A refusal that concerns the page as a whole, when it is opened or with the
 *  click; null: any other. */
function refusedPage(e: unknown): Instead | null {
  if (!(e instanceof Refusal)) return null;
  const { reason, until } = e.params;
  switch (e.code) {
    case "billing_disabled":
      return { kind: "off" };
    case "unknown_plan":
    case "no_contract":
      return { kind: "go", to: "/pricing" };
    // They have it, or have booked it: the account says which.
    case "same_plan":
      return { kind: "go", to: ACCOUNT_PATH };
    case "already_subscribed":
      return { kind: "haveOne" };
    case "sale_closed":
    case "test_mode_testers_only":
      return { kind: "closed" };
    case "order_pause":
      return until ? { kind: "pause", until } : null;
    case "change_blocked":
      return isBlocked(reason) ? { kind: "blocked", reason } : null;
    default:
      return null;
  }
}

/** The page couldn't be opened. */
export const insteadOf = (error: unknown): Instead => refusedPage(error) ?? { kind: "failed", error };

/** What a click on "Zahlungspflichtig bestellen" ended in when it wasn't an
 *  order. */
export type Refused =
  /** The page isn't the one that can be ordered from any more: its words, or
   *  whether anything can be ordered at all. Look again. */
  | { kind: "changed" }
  | { kind: "tick"; tick: TickKey }
  /** One of our sentences; `anew`: this click is over at the server, the
   *  next one is another (a new token). Without it the same click is sent
   *  again, so it is never ordered twice. */
  | { kind: "say"; key: OrderKey; anew: boolean }
  /** Anything else (the session): in the words of lib/errors. */
  | { kind: "error"; error: unknown };

const SAYS: Record<string, [key: OrderKey, anew: boolean]> = {
  email_missing: ["emailMissing", false],
  order_busy: ["busy", false],
  too_many_requests: ["tooMany", false],
  order_ended: ["ended", true],
  checkout_failed: ["failed", true],
  change_failed: ["changeFailed", true],
};

export function afterClick(error: unknown): Refused {
  if (refusedWith(error, "texts_changed") || refusedPage(error)) return { kind: "changed" };
  if (refusedWith(error, "tick_missing") && error.params.tick) return { kind: "tick", tick: error.params.tick };
  const said = error instanceof Refusal ? SAYS[error.code] : undefined;
  if (said) return { kind: "say", key: said[0], anew: said[1] };
  return outcomeUnknown(error) ? { kind: "say", key: "unsure", anew: false } : { kind: "error", error };
}
