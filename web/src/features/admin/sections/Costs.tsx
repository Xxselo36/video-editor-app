"use client";
/**
 * Costs: what the providers (Groq, Claude, Modal) cost today, in 7 and in 30
 * days, day by day, what it went for, and how far the emergency brake is.
 * By provider isn't told: the ledger books per stage (backend/costs.py).
 */
import r from "@/features/settings/settings.module.css";
import s from "../admin.module.css";
import { day, ms, usd, usdHead, usdRound } from "../format";
import type { AdminKey } from "../messages";
import { Load, Section, useDashboard, useSnapshot, useStrings } from "../parts";
import { SkeletonCosts } from "../Skeleton";
import { blockOf } from "../store";
import type { Costs, Guard } from "../types";
import { CostChart } from "./CostChart";

const STAGES: Record<string, AdminKey> = {
  analyze: "stage.analyze",
  render: "stage.render",
  span: "stage.span",
  spec_render: "stage.spec_render",
};
const DAY = 86_400_000;

function Figures({ costs }: { costs: Costs }) {
  const { t, lang } = useStrings();
  const figures = [
    [t("costs.today"), usdHead(costs.today.providers, lang)],
    [t("costs.days7"), usdHead(costs.last_7d.providers, lang)],
    [t("costs.days30"), usdHead(costs.last_30d.providers, lang)],
  ];
  return (
    <dl className={s.figures} data-long={figures.some(([, amount]) => amount.length > 7) || undefined} data-testid="admin-cost-figures">
      {figures.map(([name, amount]) => (
        <div key={name} className={s.figure}>
          <dt>{name}</dt>
          <dd>{amount}</dd>
        </div>
      ))}
    </dl>
  );
}

function Stages({ stages }: { stages: Costs["by_stage_30d"] }) {
  const { t, lang } = useStrings();
  // Stages without a name here are one "Other".
  const sums = new Map<AdminKey, number>();
  for (const { stage, providers } of stages) {
    const key = STAGES[stage] ?? "stage.other";
    sums.set(key, (sums.get(key) ?? 0) + providers);
  }
  const rows = [...sums].filter(([, amount]) => amount > 0).sort((a, b) => b[1] - a[1]);
  if (!rows.length) return null;
  return (
    <div data-testid="admin-cost-stages">
      <h3 className={s.cardTitle}>{t("costs.stages")}</h3>
      <ul className={s.stages} role="list">
        {rows.map(([key, amount]) => (
          <li key={key}>
            <span>{t(key)}</span>
            <span aria-hidden="true">
              <span className={s.stageBar} style={{ display: "block", width: `${(amount / rows[0][1]) * 100}%` }} />
            </span>
            <span className={s.stageAmount}>{usd(amount, lang)}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** The emergency brake for everyone, and how near it is. */
function Brake({ guard }: { guard: Guard }) {
  const { t, lang } = useStrings();
  const { state, usd_24h: spent, level_usd: level } = guard.breaker;
  const on = guard.mode === "on";
  const pulled = on && (state === "uploads" || state === "all");
  const pct = level && spent !== null ? Math.min(100, (spent / level) * 100) : 0;
  const text = !on
    ? t("brake.idle")
    : !level
      ? t("brake.off")
      : t(pulled ? (state === "all" ? "brake.all" : "brake.uploads") : "brake.open", {
          level: usdRound(level, lang),
          double: usdRound(level * 2, lang),
        });
  return (
    <div className={s.brake} data-testid="admin-brake">
      <div className={s.brakeHead}>
        <h3 className={s.brakeTitle}>{t("brake.title")}</h3>
        {level !== null && spent !== null && (
          <span className={s.brakeAmount}>{t("brake.of", { amount: usd(spent, lang), level: usdRound(level, lang) })}</span>
        )}
      </div>
      {level !== null && (
        <span className={s.meter} data-tone={pct >= 100 ? "danger" : pct >= 50 ? "warn" : undefined} aria-hidden="true">
          <i style={{ width: `${pct}%` }} />
        </span>
      )}
      <p className={s.brakeText} data-pulled={pulled || undefined}>
        {text}
      </p>
    </div>
  );
}

/** What belongs to the sums above it: "Of which you **9.80 $** · …" (the
 *  amounts stand out), and while the ledger is younger than they reach back,
 *  since when it counts at all. */
function About({ costs, now }: { costs: Costs; now: number }) {
  const { t, lang } = useStrings();
  const { owner, tests } = costs.last_30d;
  const since = ms(costs.ledger_since);
  const split = owner > 0 || tests > 0;
  const young = since !== null && now - since < 30 * DAY;
  if (!split && !young) return null;
  const amounts: Record<string, number> = { "{you}": owner, "{tests}": tests };
  return (
    <div className={s.line}>
      {split && (
        <p>
          {t("costs.split")
            .split(/(\{you\}|\{tests\})/)
            .map((part, i) => (part in amounts ? <b key={i}>{usd(amounts[part], lang)}</b> : part))}
        </p>
      )}
      {young && <p>{t("costs.since", { date: day(since, lang) })}</p>}
    </div>
  );
}

export function CostsSection() {
  const { t, lang } = useStrings();
  const { store } = useDashboard();
  const snapshot = useSnapshot(store.overview);
  const guard = blockOf(snapshot, "guard");
  return (
    <Section id="costs" title={t("costs.title")} meta={t("costs.meta")}>
      <Load part={blockOf(snapshot, "costs")} retry={store.overview.load} skeleton={<SkeletonCosts />}>
        {(costs, now) => {
          const server = costs.last_30d.railway_est;
          return (
            <div className={r.card}>
              <Figures costs={costs} />
              <About costs={costs} now={now} />
              <CostChart daily={costs.daily} />
              <Stages stages={costs.by_stage_30d} />
              {server > 0 && <p className={s.line}>{t("costs.server", { amount: usd(server, lang) })}</p>}
              {guard.data && <Brake guard={guard.data} />}
            </div>
          );
        }}
      </Load>
    </Section>
  );
}
