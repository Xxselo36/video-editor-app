"use client";
/**
 * /app/admin, for the owner alone (GET /me `admin`): everyone else finds no
 * such page, as the server answers them on every owner route — that is the
 * guard, this only spares them an empty dashboard. While /me isn't known the
 * page keeps its place; if /me fails, or the server can't tell yet who it is
 * (Clerk didn't answer it), it says so, and never "not found": it may be the
 * owner.
 *
 * The dashboard and its words are a chunk of their own, on its way while /me
 * is asked.
 */
import dynamic from "next/dynamic";
import { notFound } from "next/navigation";
import { useEffect } from "react";
import { AppPage } from "@/components/AppPage";
import { EmptyState, EMPTY_TINT } from "@/components/EmptyState";
import { PageTitle } from "@/components/PageTitle";
import { cx } from "@/components/ui/cx";
import { useLang, useT } from "@/i18n";
import { isOwner, whoUnknown } from "@/lib/access";
import { refreshMe, useMe } from "@/lib/account";
import s from "./admin.module.css";
import { ADMIN_TITLE, dashLang, WHO_UNKNOWN } from "./entry";
import { SkeletonPage } from "./Skeleton";

const load = () => import("./Dashboard").then((m) => m.Dashboard);
const Dashboard = dynamic(load, { ssr: false, loading: () => <Waiting /> });

function Waiting() {
  return (
    <div className={s.page}>
      <div className={s.head}>
        <div>
          <PageTitle bar={ADMIN_TITLE} edge="none">
            {ADMIN_TITLE}
          </PageTitle>
          <div className={cx("skeleton", s.skeletonMeta)} aria-hidden="true" />
        </div>
      </div>
      <SkeletonPage />
    </div>
  );
}

export function AdminPage() {
  const t = useT();
  const lang = dashLang(useLang());
  const { status, me } = useMe();
  useEffect(() => {
    void load().catch(() => {});
  }, []);
  const owner = isOwner(me);
  const unknown = !owner && whoUnknown(me);
  if (me && !owner && !unknown) notFound();
  return (
    <AppPage width="6xl">
      {owner ? (
        <Dashboard me={me} />
      ) : unknown || status === "error" ? (
        <>
          <PageTitle bar={ADMIN_TITLE}>{ADMIN_TITLE}</PageTitle>
          <EmptyState testId="admin-unreachable" title={unknown ? WHO_UNKNOWN[lang] : t("app.notice.offline")} alert>
            <button type="button" className={EMPTY_TINT} onClick={() => void refreshMe()}>
              {t("app.errors.tryAgain")}
            </button>
          </EmptyState>
        </>
      ) : (
        <Waiting />
      )}
    </AppPage>
  );
}
