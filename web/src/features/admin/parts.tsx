"use client";
/**
 * What the dashboard's sections are built from: the words and the shared
 * things (useDashboard), a section with its heading, and the states every
 * section has (Load): its shape while it loads, a line with a way to try
 * again when it didn't, and the last good numbers with their time when only
 * the newest reload failed.
 */
import { createContext, use, useCallback, useEffect, useState, useSyncExternalStore, type MouseEvent, type ReactNode } from "react";
import { ChevronDown } from "lucide-react";
import { buttonClass, PRESS } from "@/components/ui/Button";
import { cx } from "@/components/ui/cx";
import { Icon } from "@/components/ui/Icon";
import r from "@/features/settings/settings.module.css";
import { useLang } from "@/i18n";
import s from "./admin.module.css";
import { dashLang, type DashLang } from "./entry";
import { clockTime } from "./format";
import { SAY, type Say } from "./messages";
import type { Resource, Snapshot } from "./resource";
import type { AdminStore, Part } from "./store";

export function useStrings(): { t: Say; lang: DashLang } {
  const lang = dashLang(useLang());
  return { t: SAY[lang], lang };
}

export type DashboardValue = {
  store: AdminStore;
  /** The owner's own account: "you" in the lists. */
  myId: string | null;
  /** Say what was done (the toast). */
  tell: (text: string) => void;
};
export const DashboardContext = createContext<DashboardValue | null>(null);
export function useDashboard(): DashboardValue {
  const value = use(DashboardContext);
  if (!value) throw new Error("outside the dashboard");
  return value;
}

export const useSnapshot = <T, Q>(resource: Resource<T, Q>): Snapshot<T, Q> =>
  useSyncExternalStore(resource.subscribe, resource.get, resource.get);

/** Ask for a list again once what is open in it has closed (a form keeps the
 *  list still until then). */
export function useReload(load: () => Promise<void>): () => void {
  const [times, setTimes] = useState(0);
  useEffect(() => {
    if (times) void load();
  }, [times, load]);
  return useCallback(() => setTimes((n) => n + 1), []);
}

/** A small button of a card: 44 px to a finger. */
export const SMALL_BUTTON = cx(PRESS, "pointer-coarse:min-h-11 touch-manipulation select-none whitespace-nowrap");
export const TINT_BUTTON = cx(buttonClass("tint", "sm"), SMALL_BUTTON, "disabled:opacity-60");

const SECTION_IDS = ["sale", "contracts", "warnings", "beta", "costs", "videos", "users", "revenue"] as const;
export type SectionId = (typeof SECTION_IDS)[number];
/** The sections, in the page's order; the jumps lead to them. First whether
 *  plans can be ordered (once there is a key of Stripe's), then the contracts
 *  (a refund has a deadline), only while billing is on. */
export const sectionsOf = (there: { sale: boolean; contracts: boolean }): readonly SectionId[] =>
  SECTION_IDS.filter((id) => (id === "sale" || id === "contracts" ? there[id] : true));
export const sectionElement = (id: SectionId) => document.getElementById(`admin-${id}`);
/** The focus to a section's heading, where it doesn't move the page. */
export const focusSection = (id: SectionId) => sectionElement(id)?.querySelector("h2")?.focus({ preventScroll: true });

/** Scrolls as far as it takes to have all of it between the bars, or its start
 *  if it is taller: in the room its section keeps when one jumps there. (For
 *  the browser's "nearest" what lies behind a bar is in view.) */
export function intoView(el: HTMLElement | null) {
  const section = el?.closest("section");
  if (!el || !section) return;
  const { scrollMarginTop, scrollMarginBottom } = getComputedStyle(section);
  const { top, bottom } = el.getBoundingClientRect();
  const above = top - parseFloat(scrollMarginTop);
  const below = bottom + parseFloat(scrollMarginBottom) - window.innerHeight;
  window.scrollBy(0, Math.min(above, Math.max(below, 0)));
}

export function Section({ id, title, meta, className, children }: { id: SectionId; title: string; meta?: string; className?: string; children: ReactNode }) {
  const heading = `admin-${id}-h`;
  return (
    <section
      id={`admin-${id}`}
      className={cx(s.section, className)}
      // (Clear of what sticks at the top: inline, the shell's own rule for
      // everything in #main is stronger than a class.)
      style={{ scrollMarginTop: "var(--clear)" }}
      aria-labelledby={heading}
      data-testid={`admin-${id}`}
    >
      <div className={s.sectionHead}>
        <h2 id={heading} tabIndex={-1} className={s.sectionTitle}>
          {title}
        </h2>
        {meta && <span className={s.sectionMeta}>{meta}</span>}
      </div>
      {children}
    </section>
  );
}

export function Load<T>({
  part,
  retry,
  skeleton,
  children,
}: {
  part: Part<T>;
  retry: () => Promise<void>;
  skeleton: ReactNode;
  children: (data: T, at: number) => ReactNode;
}) {
  const { t, lang } = useStrings();
  // Answered, the button is gone: its focus goes to the section's heading.
  const again = (e: MouseEvent<HTMLButtonElement>) => {
    const button = e.currentTarget;
    const heading = button.closest("section")?.querySelector("h2");
    void retry().then(() => {
      if (!button.isConnected) heading?.focus({ preventScroll: true });
    });
  };
  if (part.data === null) {
    if (!part.failed) return skeleton;
    return (
      <div className={r.card} data-testid="admin-failed">
        <div className={s.failed}>
          <span>{t("loadFailed")}</span>
          <button type="button" className={TINT_BUTTON} onClick={again}>
            {t("retry")}
          </button>
        </div>
      </div>
    );
  }
  return (
    <>
      {part.failed && (
        <p className={s.stale} data-testid="admin-stale">
          {t("stale", { time: clockTime(part.at, lang) })}
          <button type="button" className={s.textButton} onClick={again}>
            {t("retry")}
          </button>
        </p>
      )}
      {children(part.data, part.at)}
    </>
  );
}

/** A row of a card that opens and closes what belongs to it. */
export function More({ open, onToggle, testId, expanded, children }: { open: boolean; onToggle: () => void; testId: string; expanded?: boolean; children: ReactNode }) {
  const toggle = (e: MouseEvent<HTMLButtonElement>) => {
    const button = e.currentTarget;
    onToggle();
    // Closed again, the card ends far above: the button stays in view.
    if (open) requestAnimationFrame(() => intoView(button));
  };
  return (
    <button type="button" className={s.more} aria-expanded={expanded} onClick={toggle} data-testid={testId}>
      {children}
      <span className={s.moreIcon} data-open={open || undefined}>
        <Icon icon={ChevronDown} size={18} />
      </span>
    </button>
  );
}

/** A list's last row: all of it, or its beginning again (the words say
 *  which, so no expanded state beside them). */
export function ShowAll({ open, count, onToggle }: { open: boolean; count: number; onToggle: () => void }) {
  const { t } = useStrings();
  return (
    <More open={open} onToggle={onToggle} testId="admin-show-all">
      {open ? t("showLess") : t("showAll", { count })}
    </More>
  );
}

/** Facts in a line under a name, a dot between them: a line breaks between
 *  two facts, inside one only where it is longer than the line. */
export function Facts({ items }: { items: ReactNode[] }) {
  return items.filter((x) => x !== null && x !== false && x !== undefined).map((item, i) => (
    <span key={i} className={s.fact}>
      {item}
    </span>
  ));
}

const numbers = new Map<string, number>();
/** A number for an address, the same while the page lives: a row is known by
 *  it wherever the address itself must not stand (an id in the page). */
export function numberOf(email: string): number {
  const known = numbers.get(email);
  if (known !== undefined) return known;
  numbers.set(email, numbers.size + 1);
  return numbers.size;
}
