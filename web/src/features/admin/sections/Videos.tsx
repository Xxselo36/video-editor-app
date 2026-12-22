"use client";
/** Videos: what is being worked on or waits in line, and what failed in the
 *  last 24 hours, by cause (deleted videos count too: the server reads its
 *  event log). Two questions to the server: one that fails leaves the other. */
import { useState } from "react";
import { CircleX, FileX, UserX, type LucideIcon } from "lucide-react";
import { cx } from "@/components/ui/cx";
import { Icon } from "@/components/ui/Icon";
import r from "@/features/settings/settings.module.css";
import { plural } from "@/lib/i18n/plural";
import s from "../admin.module.css";
import { failureName, sortFailures } from "../failures";
import { duration, ms, percent, videoLength, withinDay } from "../format";
import type { AdminKey } from "../messages";
import { Facts, Load, Section, ShowAll, useDashboard, useSnapshot, useStrings } from "../parts";
import { SkeletonRows } from "../Skeleton";
import { partOf } from "../store";
import type { Failures, Fault, Owner, RunningJob, RunningJobs } from "../types";

/** Rows before "Show all". */
const FIRST = 6;

/** Whose video: you, the address, or what there is instead of one. */
export function OwnerName({ owner }: { owner: Owner }) {
  const { t } = useStrings();
  const { myId } = useDashboard();
  if (!owner) return t("noAccount");
  if (owner.id === myId) return t("you");
  return owner.email ? <span className={s.address}>{owner.email}</span> : t("noEmail");
}

function JobRow({ job }: { job: RunningJob }) {
  const { t, lang } = useStrings();
  const exporting = job.kind === "render";
  const what = job.waiting
    ? t(exporting ? "videos.waitExport" : "videos.waitAnalysis")
    : `${t(exporting ? "videos.export" : "videos.analysis")} · ${percent(job.progress, lang)}`;
  const length = (exporting ? job.output_minutes : null) ?? job.video_minutes;
  return (
    <li
      className={cx(r.row, s.job)}
      data-kind={job.kind}
      data-waiting={job.waiting || undefined}
      data-testid="admin-job"
    >
      <span className={s.jobDot} aria-hidden="true" />
      <span className={r.label}>
        <span className={r.name}>{what}</span>
        <span className={s.userFacts}>
          <Facts
            items={[
              <OwnerName key="owner" owner={job.owner} />,
              length !== null && videoLength(length, t),
              job.waiting && job.queue_position !== null && t("videos.place", { n: job.queue_position }),
              job.age_s !== null && t("videos.since", { duration: duration(job.age_s, t) }),
              job.test && t("videos.test"),
            ]}
          />
        </span>
      </span>
      {!job.waiting && <span className={s.jobBar} style={{ width: `${Math.min(100, Math.max(0, job.progress))}%` }} aria-hidden="true" />}
    </li>
  );
}

function Running({ jobs }: { jobs: RunningJobs }) {
  const { t } = useStrings();
  const [all, setAll] = useState(false);
  const shown = all ? jobs.jobs : jobs.jobs.slice(0, FIRST);
  return (
    <div className={r.card} data-testid="admin-running">
      <h3 className={s.cardTitle}>{t("videos.now")}</h3>
      {shown.length ? (
        <ul className={s.list} role="list">
          {shown.map((job) => (
            <JobRow key={job.id} job={job} />
          ))}
        </ul>
      ) : (
        <p className={s.quiet}>{t("videos.nothing")}</p>
      )}
      {jobs.jobs.length > FIRST && <ShowAll open={all} count={jobs.jobs.length} onToggle={() => setAll(!all)} />}
    </div>
  );
}

const FAULT: Record<Fault, { icon: LucideIcon; says: AdminKey }> = {
  ours: { icon: CircleX, says: "fault.ours" },
  file: { icon: FileX, says: "fault.file" },
  account: { icon: UserX, says: "fault.account" },
};

function Failed({ failures, now }: { failures: Failures; now: number }) {
  const { t, lang } = useStrings();
  const [all, setAll] = useState(false);
  const groups = sortFailures(failures.groups_24h);
  const shown = all ? groups : groups.slice(0, FIRST);
  return (
    <div className={r.card} data-testid="admin-failures">
      <h3 className={s.cardTitle}>{t("videos.failed")}</h3>
      {shown.length ? (
        <ul className={s.list} role="list">
          {shown.map((g) => {
            const { key, code } = failureName(g);
            const { icon, says } = FAULT[g.fault] ?? FAULT.ours;
            const last = ms(g.last_at);
            return (
              <li key={`${g.kind} ${g.code}`} className={r.row} data-testid="admin-failure" data-fault={g.fault}>
                <span className={r.tile} data-tone={g.fault === "ours" ? "danger" : undefined} aria-hidden="true">
                  <Icon icon={icon} />
                </span>
                <span className={r.label}>
                  <span className={r.name}>{t(key)}</span>
                  <span className={s.userFacts}>
                    <Facts
                      items={[
                        t(says),
                        code && t("f.code", { code }),
                        last !== null && t("videos.last", { time: withinDay(last, now, t, lang) }),
                        <OwnerName key="owner" owner={g.last_owner} />,
                      ]}
                    />
                  </span>
                </span>
                <span className={s.times}>
                  <span aria-hidden="true">{g.count}×</span>
                  <span className="sr-only">
                    {t(plural<AdminKey>(lang, g.count, { one: "videos.times.one", other: "videos.times.other" }), { count: g.count })}
                  </span>
                </span>
              </li>
            );
          })}
        </ul>
      ) : (
        <p className={s.quiet}>{t("videos.noFailures")}</p>
      )}
      {groups.length > FIRST && <ShowAll open={all} count={groups.length} onToggle={() => setAll(!all)} />}
    </div>
  );
}

export function Videos() {
  const { t, lang } = useStrings();
  const { store } = useDashboard();
  const running = partOf(useSnapshot(store.running));
  const failures = partOf(useSnapshot(store.failures));
  const waiting = running.data?.counts.waiting ?? 0;
  const working = (running.data?.total ?? 0) - waiting;
  const failed = failures.data?.counts["24h"].total ?? 0;
  const meta = [
    working > 0 && t("videos.meta.running", { count: working }),
    waiting > 0 && t("videos.meta.waiting", { count: waiting }),
    failed > 0 && t(plural<AdminKey>(lang, failed, { one: "videos.meta.failed.one", other: "videos.meta.failed.other" }), { count: failed }),
  ].filter(Boolean);
  return (
    <Section id="videos" title={t("videos.title")} meta={meta.join("\u00a0· ") || undefined} className={s.wide}>
      <div className={cx(s.cards, s.sideBySide)}>
        <div className={s.cards}>
          <Load part={running} retry={store.running.load} skeleton={<SkeletonRows count={2} tile />}>
            {(jobs) => <Running jobs={jobs} />}
          </Load>
        </div>
        <div className={s.cards}>
          <Load part={failures} retry={store.failures.load} skeleton={<SkeletonRows count={2} tile />}>
            {(list, now) => <Failed failures={list} now={now} />}
          </Load>
        </div>
      </div>
    </Section>
  );
}
