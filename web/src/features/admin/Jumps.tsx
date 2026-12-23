"use client";
/**
 * One row of jumps to the page's sections, for as long as they are in one
 * column (below 1100 px): on phones it sticks under the top bar. A jump
 * scrolls there and puts the focus on the section's heading, with no entry
 * in the browser's history (Back leaves the page, as everywhere).
 */
import { useEffect, useRef, useState, type MouseEvent } from "react";
import s from "./admin.module.css";
import { focusSection, sectionElement, sectionsOf, useDashboard, useSnapshot, useStrings, type SectionId } from "./parts";
import { saleShown } from "./sale";
import { shownWarnings } from "./warnings";

export function Jumps() {
  const { t, lang } = useStrings();
  const { store } = useDashboard();
  const overview = useSnapshot(store.overview).data?.last;
  const beta = useSnapshot(store.beta).data?.counts;
  const running = useSnapshot(store.running).data?.total;
  const users = useSnapshot(store.users).data?.counts.all;
  const cases = useSnapshot(store.contracts).data?.open;
  const warnings = overview ? shownWarnings(overview, lang) : [];
  const mark = useRef<HTMLDivElement>(null);
  const strip = useRef<HTMLElement>(null);
  const [stuck, setStuck] = useState(false);

  useEffect(() => {
    const [from, bar] = [mark.current, strip.current];
    if (!from || !bar || typeof IntersectionObserver === "undefined") return;
    // Stuck once the spot it started from is above its sticky top.
    const top = parseFloat(getComputedStyle(bar).top) || 0;
    const io = new IntersectionObserver(([e]) => setStuck(!e.isIntersecting && e.boundingClientRect.top < top + 1), {
      rootMargin: `${-(top + 1)}px 0px 0px 0px`,
    });
    io.observe(from);
    return () => io.disconnect();
  }, []);

  const counts: Partial<Record<SectionId, number>> = {
    contracts: cases || undefined,
    warnings: warnings.length || undefined,
    beta: beta && beta.active + beta.pending,
    videos: running,
    users,
  };
  /** Something is wrong there, or waits for the owner. */
  const flags: Partial<Record<SectionId, "danger" | "warn">> = {
    contracts: cases ? "warn" : undefined,
    warnings: warnings.length ? (warnings.some((w) => w.level === "danger") ? "danger" : "warn") : undefined,
  };
  const jump = (e: MouseEvent, id: SectionId) => {
    // (In a new tab, the link is a link.)
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    sectionElement(id)?.scrollIntoView({ behavior: still ? "instant" : "smooth" });
    focusSection(id);
  };

  return (
    <>
      <div ref={mark} className={s.stripMark} aria-hidden="true" />
      <nav ref={strip} className={s.strip} aria-label={t("page.sections")} data-shell-bar="strip" data-stuck={stuck || undefined} data-testid="admin-jumps">
        <ul className={s.jumps} role="list">
          {sectionsOf({ sale: saleShown(overview, store.selling), contracts: store.selling }).map((id) => (
            <li key={id}>
              <a href={`#admin-${id}`} className={s.jump} onClick={(e) => jump(e, id)}>
                {flags[id] && <span className={s.flag} data-level={flags[id]} aria-hidden="true" />}
                {t(`${id}.title`)}
                {counts[id] !== undefined && <span className={s.count}>{counts[id]}</span>}
              </a>
            </li>
          ))}
        </ul>
      </nav>
    </>
  );
}
