"use client";
/**
 * The owner's dashboard: the contracts (once plans are sold), warnings, the
 * beta list, costs, videos, users and (once there is some) revenue. Each part
 * is asked, fails and is tried again on its own (./store); all of them anew
 * every minute while the page is in view, and by the refresh button.
 */
import { useCallback, useEffect, useMemo, useState } from "react";
import { RefreshCw } from "lucide-react";
import { PageTitle } from "@/components/PageTitle";
import { useInShell } from "@/components/shell/useShell";
import { buttonClass } from "@/components/ui/Button";
import { cx } from "@/components/ui/cx";
import { Icon } from "@/components/ui/Icon";
import { IconButton } from "@/components/ui/IconButton";
import { Toast } from "@/components/ui/Toast";
import type { Me } from "@/lib/account";
import s from "./admin.module.css";
import { ADMIN_TITLE } from "./entry";
import { clockTime } from "./format";
import { Jumps } from "./Jumps";
import { DashboardContext, SMALL_BUTTON, useDashboard, useSnapshot, useStrings, type DashboardValue } from "./parts";
import { reloadWhileVisible } from "./resource";
import { BetaList } from "./sections/BetaList";
import { Contracts } from "./sections/Contracts";
import { CostsSection } from "./sections/Costs";
import { Revenue } from "./sections/Revenue";
import { Users } from "./sections/Users";
import { Videos } from "./sections/Videos";
import { Warnings } from "./sections/Warnings";
import { createAdminStore } from "./store";

const TOAST_MS = 4000;

function Head() {
  const { t, lang } = useStrings();
  const { store } = useDashboard();
  const inShell = useInShell();
  const at = useSnapshot(store.overview).data?.at;
  const [refreshing, setRefreshing] = useState(false);
  // For screen readers: what the refresh came to. (The minute's own reload
  // says nothing.)
  const [said, setSaid] = useState("");
  const refresh = async () => {
    if (refreshing) return;
    setRefreshing(true);
    setSaid("");
    const ok = await store.refresh();
    const now = store.overview.get().data?.at;
    setRefreshing(false);
    setSaid(ok && now ? t("page.refreshed", { time: clockTime(now, lang) }) : t("page.someFailed"));
  };
  const icon = <Icon icon={RefreshCw} size={20} className={refreshing ? s.spin : undefined} />;
  return (
    <div className={s.head}>
      <div>
        <PageTitle
          bar={ADMIN_TITLE}
          edge="none"
          trailing={
            <IconButton label={t("page.refresh")} className={s.barRefresh} onClick={() => void refresh()} data-testid="admin-refresh-bar">
              {icon}
            </IconButton>
          }
        >
          {ADMIN_TITLE}
        </PageTitle>
        <p className={s.headMeta}>
          <span data-testid="admin-as-of">{at === undefined ? t("page.loading") : t("page.asOf", { time: clockTime(at, lang) })}</span>
          <span>{t("page.onlyYou")}</span>
        </p>
        <p role="status" className="sr-only" data-testid="admin-said">
          {said}
        </p>
      </div>
      <button
        type="button"
        className={cx(buttonClass("tint", "sm"), SMALL_BUTTON, "items-center gap-2", s.headRefresh)}
        // (Without the app's shell there is no top bar to hold the other one.)
        style={inShell ? undefined : { display: "inline-flex" }}
        onClick={() => void refresh()}
        data-testid="admin-refresh"
      >
        <Icon icon={RefreshCw} size={16} className={refreshing ? s.spin : undefined} />
        {t("page.refresh")}
      </button>
    </div>
  );
}

/** Is billing on? (With a test key it is off for an owner who isn't one of
 *  its testers; the contracts are there all the same.) */
const isSelling = (me: Me | null) => me?.billing?.enabled === true || me?.billing?.reason === "test_mode";

export function Dashboard({ me }: { me: Me | null }) {
  const { lang } = useStrings();
  const [store] = useState(() => createAdminStore(isSelling(me)));
  const [toast, setToast] = useState<{ text: string } | null>(null);

  useEffect(() => {
    const stop = reloadWhileVisible(() => void store.refresh(true));
    return () => {
      stop();
      store.stop();
    };
  }, [store]);

  useEffect(() => {
    if (!toast) return;
    const id = setTimeout(() => setToast(null), TOAST_MS);
    return () => clearTimeout(id);
  }, [toast]);

  const tell = useCallback((text: string) => setToast({ text }), []);
  const myId = me?.user?.id ?? null;
  const value = useMemo<DashboardValue>(() => ({ store, myId, tell }), [store, myId, tell]);

  return (
    <DashboardContext value={value}>
      {/* (The app around it may be in a language of its own.) */}
      <div className={s.page} lang={lang} data-testid="admin">
        <Head />
        <Jumps />
        <div className={s.grid}>
          {store.selling && <Contracts />}
          <div className={s.left}>
            <Warnings />
            <BetaList />
          </div>
          <CostsSection />
          <Videos />
          <Users />
          <Revenue />
        </div>
      </div>
      {toast && (
        <Toast onDismiss={() => setToast(null)} testId="admin-toast">
          {toast.text}
        </Toast>
      )}
    </DashboardContext>
  );
}
