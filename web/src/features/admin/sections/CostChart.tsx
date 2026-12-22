"use client";
/**
 * The costs of the last 30 days, a bar each: one series, so the title names
 * it and no legend does. Only the highest day carries its amount; the day
 * under the pointer or the finger says its own. The same numbers stand in a
 * table, one button away (keyboards and screen readers have them there).
 */
import { useEffect, useId, useRef, useState, type CSSProperties, type PointerEvent } from "react";
import s from "../admin.module.css";
import { niceTop, peakIndex } from "../chart";
import { day, localDay, usd, usdRound } from "../format";
import { useStrings } from "../parts";
import type { Costs } from "../types";

/** Which side a label near the edge keeps to. */
const edge = (i: number, n: number) => (i < n * 0.12 ? "start" : i >= n * 0.88 ? "end" : undefined);
const at = (i: number, n: number) => ({ "--at": `${((i + 0.5) / n) * 100}%` }) as CSSProperties;

export function CostChart({ daily }: { daily: Costs["daily"] }) {
  const { t, lang } = useStrings();
  const [table, setTable] = useState(false);
  const [on, setOn] = useState<number | null>(null);
  const plot = useRef<HTMLDivElement>(null);
  const titleId = useId();

  // A tapped day stays until the next tap somewhere else.
  useEffect(() => {
    if (on === null) return;
    const outside = (e: globalThis.PointerEvent) => {
      if (!plot.current?.contains(e.target as Node)) setOn(null);
    };
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [on]);

  const n = daily.length;
  const amounts = daily.map((d) => d.providers);
  const top = niceTop(Math.max(0, ...amounts));
  const peak = peakIndex(amounts);
  const name = (i: number) => {
    const when = localDay(daily[i].date);
    return when === null ? daily[i].date : day(when, lang);
  };
  if (!n || !top) return <p className={s.quiet}>{t("costs.none")}</p>;

  const point = (e: PointerEvent<HTMLDivElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    setOn(Math.min(n - 1, Math.max(0, Math.floor(((e.clientX - box.left) / box.width) * n))));
  };

  return (
    <figure className={s.chart} aria-labelledby={titleId} data-testid="admin-cost-chart">
      <figcaption className={s.chartHead}>
        <span id={titleId}>{t("costs.perDay")}</span>
        <button type="button" className={s.textButton} onClick={() => setTable(!table)} data-testid="admin-cost-view">
          {t(table ? "costs.asChart" : "costs.asTable")}
        </button>
      </figcaption>
      {table ? (
        <table className={s.dayTable}>
          <caption className="sr-only">{t("costs.caption")}</caption>
          <thead>
            <tr>
              <th scope="col">{t("costs.day")}</th>
              <th scope="col">{t("costs.amount")}</th>
            </tr>
          </thead>
          <tbody>
            {daily
              .map((d, i) => (
                <tr key={d.date}>
                  <th scope="row">{i === n - 1 ? t("costs.today") : name(i)}</th>
                  <td>{usd(d.providers, lang)}</td>
                </tr>
              ))
              .reverse()}
          </tbody>
        </table>
      ) : (
        <div className={s.plotArea}>
          <div className={s.scale} aria-hidden="true">
            <span>
              <i>{usdRound(top, lang)}</i>
            </span>
            <span>
              <i>{usdRound(top / 2, lang)}</i>
            </span>
          </div>
          <div
            ref={plot}
            className={s.plot}
            role="img"
            aria-label={t("costs.chart", {
              from: name(0),
              peak: usd(amounts[peak], lang),
              peakDay: name(peak),
              today: usd(amounts[n - 1], lang),
            })}
            onPointerMove={point}
            onPointerDown={point}
            onPointerLeave={(e) => e.pointerType === "mouse" && setOn(null)}
          >
            <span className={s.gridline} style={{ bottom: "100%" }} />
            <span className={s.gridline} style={{ bottom: "50%" }} />
            {amounts.map((amount, i) => (
              <span key={daily[i].date} className={s.column} data-today={i === n - 1 || undefined} data-on={i === on || undefined}>
                {/* (A day with costs is never invisible.) */}
                <span className={s.bar} style={{ height: amount > 0 ? `max(2px, ${(amount / top) * 100}%)` : 0 }} />
              </span>
            ))}
            {on === null ? (
              <span className={s.peak} data-edge={edge(peak, n)} style={{ ...at(peak, n), bottom: `${(amounts[peak] / top) * 100}%` }}>
                {usd(amounts[peak], lang)}
              </span>
            ) : (
              <span className={s.readout} data-edge={edge(on, n)} style={at(on, n)} data-testid="admin-cost-readout">
                {on === n - 1 ? t("costs.today") : name(on)}
                <b>{usd(amounts[on], lang)}</b>
              </span>
            )}
          </div>
          <div className={s.days} aria-hidden="true">
            <span>{name(0)}</span>
            <span>{name(Math.floor(n / 2))}</span>
            <span>{t("costs.today")}</span>
          </div>
        </div>
      )}
    </figure>
  );
}
