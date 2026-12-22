"use client";
/**
 * /app/settings: Einstellungen (PR3, plan D16; Dec 2026: the owner's "not
 * too thin?" — help, the voice commands, your data, the app on the phone).
 * In this order:
 *   Admin           the owner's dashboard: for the owner alone
 *                   (features/admin/OwnerRow)
 *   App-Sprache     the app's language
 *   Sprachbefehle   every voice command in its colour with what it does,
 *                   and the voice test ("„Cleo cut“ ausprobieren")
 *   Hilfe           the editor tour once more; feedback by e-mail
 *   App aufs Handy  phones and tablets, not in the installed app
 *                   (./InstallGroup)
 *   Deine Daten     where the projects are remembered, how long they are
 *                   kept, and deleting all of them (./DeleteAll)
 *   Rechtliches     imprint, privacy, terms: the legal footer of the other
 *                   screens stays away here (app/globals.css)
 *   Konto & Abo     with accounts: email, plan and minutes, "Konto & Abo"
 *   the beta note, or "Preise" once billing is on.
 * No upload defaults: Neues Video remembers the last choices by itself
 * (PR1 D4). Browsers off v2 have no shell and no such tab: /app.
 */
import dynamic from "next/dynamic";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState, useSyncExternalStore, type ReactNode } from "react";
import {
  ArrowUpRight,
  CalendarClock,
  Check,
  ChevronRight,
  Cloud,
  FileText,
  Film,
  Flag,
  Globe,
  HardDrive,
  Mail,
  Mic,
  Pencil,
  Play,
  Scissors,
  Signpost,
  SkipForward,
  UserRound,
  type LucideIcon,
} from "lucide-react";
import { AppPage } from "@/components/AppPage";
import { PageTitle } from "@/components/PageTitle";
import { AvatarButton } from "@/components/auth/AccountMenu";
import { Icon } from "@/components/ui/Icon";
import { LANGS, setLang, useLang, useT, type Lang } from "@/i18n";
import type { MessageKey } from "@/i18n/messages/en";
import { accessOf, minutesOf } from "@/lib/access";
import { fmtMinutes, planName, useAuthState, useBillingConfig, useMe } from "@/lib/account";
import { AUTH_ENABLED, CLOSED_BETA } from "@/lib/auth";
import { BETA_RETENTION_DAYS, OPERATOR, mailto } from "@/lib/legal";
import { useStorageRule } from "@/lib/storageRule";
import { OwnerRow } from "@/features/admin/OwnerRow";
import { isFirstOpen, resetTour } from "@/features/editor/v2/tour/firstRun";
import { useProjectsV2 } from "@/features/jobs/useProjectsV2";
import { DATA_TITLE_ID, DeleteAllRowShell } from "./DeleteAllShell";
import { InstallGroup } from "./InstallGroup";
import { Cmd, Group, Label, type CmdId } from "./parts";
import s from "./settings.module.css";

// The voice test (microphone, recognizer): loaded when it opens.
const VoiceTestDialog = dynamic(
  () => import("@/features/voice-test/VoiceTestDialog").then((m) => m.VoiceTestDialog),
  { ssr: false },
);

// "Alle meine Projekte löschen" reads the jobs store: its own chunk, the
// row's shape meanwhile.
const DeleteAllRow = dynamic(() => import("./DeleteAll").then((m) => m.DeleteAllRow), {
  ssr: false,
  loading: () => <DeleteAllRowShell />,
});

// The voice command in a label, with its quotes (French: a no-break space
// inside them): in its own colour, and kept from a page translator (it is
// said in English).
const COMMAND = /(?:[„“"«「][\u00a0\u202f]?)?Cleo cut(?:[\u00a0\u202f]?[“”"»」])?/;

function withCommand(text: string): ReactNode {
  const m = COMMAND.exec(text);
  if (!m) return text;
  return (
    <>
      {text.slice(0, m.index)}
      <span className={s.cmd} translate="no">
        {m[0]}
      </span>
      {text.slice(m.index + m[0].length)}
    </>
  );
}

function LanguageRow() {
  const t = useT();
  const lang = useLang();
  return (
    <label className={s.row}>
      <span className={s.tile} aria-hidden="true">
        <Icon icon={Globe} />
      </span>
      <span className={s.langText}>
        <span className={s.name} data-testid="settings-language-name">
          {t("app.settings.appLanguage")}
        </span>
        <span className={s.value} aria-hidden="true">
          {LANGS[lang]}
        </span>
      </span>
      <Icon icon={ChevronRight} className={s.chev} />
      <select
        value={lang}
        onChange={(e) => setLang(e.target.value as Lang)}
        data-testid="language-switcher"
        className={s.select}
        aria-label={t("app.settings.appLanguage")}
      >
        {(Object.keys(LANGS) as Lang[]).map((l) => (
          <option key={l} value={l} lang={l}>
            {LANGS[l]}
          </option>
        ))}
      </select>
    </label>
  );
}

/** The voice commands as one reads them in a cheat sheet: information,
 *  not buttons. "Cleo stop" and "Cleo go" work as a pair: one row. */
const COMMANDS: { cmds: CmdId[]; tone: string; icon: LucideIcon; says: MessageKey[] }[] = [
  { cmds: ["start"], tone: "start", icon: Play, says: ["app.voice.cmd.start"] },
  { cmds: ["cut"], tone: "cut", icon: Scissors, says: ["app.voice.cmd.cut"] },
  { cmds: ["keep"], tone: "keep", icon: Check, says: ["app.voice.cmd.keep"] },
  { cmds: ["finish"], tone: "finish", icon: Flag, says: ["app.voice.cmd.finish"] },
  { cmds: ["stop", "go"], tone: "stopgo", icon: SkipForward, says: ["app.voice.cmd.stop", "app.voice.cmd.go"] },
];

function CommandRows({ onTry }: { onTry: () => void }) {
  const t = useT();
  return (
    <>
      {/* role="list": Safari drops the semantics of a list without bullets. */}
      <ul className={s.cmdList} role="list" data-testid="settings-commands">
        {COMMANDS.map(({ cmds, tone, icon, says }) => (
          <li key={tone} className={s.row} data-cmd={tone} data-testid={`settings-cmd-${tone}`}>
            <span className={s.tile} data-cmd={tone} aria-hidden="true">
              <Icon icon={icon} />
            </span>
            <Label
              name={
                <span className={s.cmdName} data-cmd={tone}>
                  {cmds.map((id, i) => (
                    <span key={id}>
                      {i > 0 && " / "}
                      <Cmd id={id} />
                    </span>
                  ))}
                </span>
              }
              sub={says.map((key) => t(key)).join(" · ")}
            />
          </li>
        ))}
      </ul>
      <button type="button" className={s.row} onClick={onTry} data-testid="settings-voice">
        <span className={s.tile} data-tone="cut" aria-hidden="true">
          <Icon icon={Mic} />
        </span>
        <Label name={withCommand(t("app.settings.voiceTry"))} />
        <Icon icon={ChevronRight} className={s.chev} />
      </button>
    </>
  );
}

const noSubscription = () => () => {};

/** "Einführung wiederholen": the editor's tour shows again the next time
 *  a project opens there (it can't start from here: it needs a project).
 *  Armed earlier (the flag is gone: a reload, back here later), the row
 *  says so too, without announcing it again. */
function TourRow() {
  const t = useT();
  const [tapped, setTapped] = useState<"armed" | "blocked" | null>(null);
  const waiting = useSyncExternalStore(noSubscription, isFirstOpen, () => false);
  const state = tapped ?? (waiting ? "armed" : "idle");
  const sub =
    state === "armed" ? t("app.settings.tourArmed") : state === "blocked" ? t("app.settings.tourBlocked") : t("app.settings.tourSub");
  return (
    <>
      <button type="button" className={s.row} onClick={() => setTapped(resetTour() ? "armed" : "blocked")} data-testid="settings-tour">
        <span className={s.tile} data-tone={state === "armed" ? "done" : undefined} aria-hidden="true">
          <Icon icon={state === "armed" ? Check : Signpost} />
        </span>
        <Label name={t("app.settings.tour")} sub={sub} subTestId="settings-tour-note" />
      </button>
      <p role="status" className="sr-only">
        {tapped ? sub : ""}
      </p>
    </>
  );
}

/** "Feedback senden": an e-mail to us (the imprint's contact), the app's
 *  language and this page in it — nothing else about the visitor. */
function FeedbackRow() {
  const t = useT();
  const lang = useLang();
  const href = mailto(OPERATOR.email, {
    subject: t("app.settings.feedbackSubject"),
    body: ["", "", t("app.settings.feedbackContext", { lang: LANGS[lang], page: t("app.nav.settings") })],
  });
  return (
    <a href={href} className={s.row} data-testid="settings-feedback">
      <span className={s.tile} aria-hidden="true">
        <Icon icon={Mail} />
      </span>
      <Label name={t("app.settings.feedback")} sub={OPERATOR.email} />
      <Icon icon={ArrowUpRight} className={s.chev} />
    </a>
  );
}

/** Deine Daten: where the projects are remembered, how long they are
 *  kept (the storage rule: so long to edit from the upload, so long the
 *  finished video from the last export; while it is off, days after the
 *  last change, every change counts), and all of them at once. */
function DataGroup() {
  const t = useT();
  const auth = useAuthState();
  const { me } = useMe();
  const config = useBillingConfig();
  const account = AUTH_ENABLED && auth.signedIn;
  // (undefined: not known yet, no days named)
  const rule = useStorageRule();
  // The beta runs every project on the Starter period; with billing on,
  // a project keeps the period of the plan it was uploaded with.
  const plan = me?.billing?.enabled && me.plan ? config?.plans.find((p) => p.id === me.plan) : undefined;
  const days = plan?.retention_days ?? BETA_RETENTION_DAYS;
  return (
    <Group id={DATA_TITLE_ID} title={t("app.settings.data")} testId="settings-data" focusable>
      <div className={s.row} data-testid="settings-data-where">
        <span className={s.tile} aria-hidden="true">
          <Icon icon={account ? Cloud : HardDrive} />
        </span>
        <Label
          name={t(account ? "app.settings.data.account" : "app.settings.data.browser")}
          sub={t(account ? "app.settings.data.accountSub" : "app.settings.data.browserSub")}
        />
      </div>
      {rule && (
        <>
          <div className={s.row} data-testid="settings-data-edit">
            <span className={s.tile} aria-hidden="true">
              <Icon icon={Pencil} />
            </span>
            <Label name={t("app.settings.data.edit", { days: rule.edit })} sub={t("app.settings.data.editSub")} />
          </div>
          <div className={s.row} data-testid="settings-data-videos">
            <span className={s.tile} aria-hidden="true">
              <Icon icon={Film} />
            </span>
            <Label name={t("app.settings.data.videos", { days: rule.keep })} sub={t("app.settings.data.videosSub")} />
          </div>
        </>
      )}
      {rule === null && (
        <div className={s.row} data-testid="settings-data-retention">
          <span className={s.tile} aria-hidden="true">
            <Icon icon={CalendarClock} />
          </span>
          <Label name={t("app.settings.data.retention", { days })} sub={t("app.settings.data.retentionSub", { days })} />
        </div>
      )}
      <DeleteAllRow />
    </Group>
  );
}

function AccountRows() {
  const t = useT();
  const lang = useLang();
  const auth = useAuthState();
  const { me } = useMe();
  const config = useBillingConfig();
  if (!auth.signedIn) return null;
  const email = auth.email ?? me?.user?.email ?? null;
  const minutes = minutesOf(me);
  const who = accessOf(me);
  const total = minutes && fmtMinutes(minutes.total, lang);
  const plan = me?.billing?.enabled && me.plan ? planName(me.plan, config) : null;
  const usage = minutes && total ? t("app.account.usageOf", { used: fmtMinutes(minutes.used, lang), limit: total }) : null;
  // The closed beta: what is left of its minutes; the owner has no limit.
  const sub =
    who === "owner"
      ? t("app.account.owner")
      : who === "beta" && minutes && total
        ? t("app.billing.betaMinutesLeft", { left: fmtMinutes(minutes.left, lang), total })
        : [plan, usage].filter(Boolean).join(" · ") || undefined;
  return (
    <Group id="settings-account-h" title={t("app.account.title")}>
      <div className={s.row} data-testid="settings-account-info">
        <span className={s.tile} aria-hidden="true">
          <Icon icon={UserRound} />
        </span>
        <Label name={email ?? t("app.account.title")} sub={sub && <span className="normal-nums">{sub}</span>} />
        <AvatarButton large />
      </div>
      <Link href="/app/account" className={s.row} data-testid="settings-account">
        {/* (No plans in the closed beta: that page is the beta access.) */}
        <Label name={t(me?.billing?.enabled || !CLOSED_BETA ? "app.settings.manageAccount" : "app.account.betaAccess")} />
        <Icon icon={ChevronRight} className={s.chev} />
      </Link>
    </Group>
  );
}

export function SettingsPage() {
  const t = useT();
  const router = useRouter();
  const v2 = useProjectsV2();
  const [voice, setVoice] = useState(false);
  const billing = Boolean(useMe().me?.billing?.enabled);

  useEffect(() => {
    if (v2 === false) router.replace("/app");
  }, [v2, router]);

  const closeVoice = () => setVoice(false);

  const title = t("app.nav.settings");
  return (
    <AppPage width="2xl">
      <div className={s.page} data-testid="settings">
        <PageTitle bar={title}>{title}</PageTitle>

        {AUTH_ENABLED && <OwnerRow />}

        <div className={s.card}>
          <LanguageRow />
        </div>

        <Group id="settings-voice-h" title={t("app.settings.voice")} testId="settings-voice-group">
          <CommandRows onTry={() => setVoice(true)} />
        </Group>

        <Group id="settings-help-h" title={t("app.settings.help")} testId="settings-help">
          <TourRow />
          <FeedbackRow />
        </Group>

        <InstallGroup />

        <DataGroup />

        <section className={s.group} aria-labelledby="settings-legal-h" data-testid="settings-legal" data-legal-links="">
          <h2 id="settings-legal-h" className={s.groupTitle}>
            {t("app.settings.legal")}
          </h2>
          <div className={s.card}>
            {(
              [
                ["/imprint", "site.footer.imprint"],
                ["/privacy", "site.footer.privacy"],
                ["/terms", "site.footer.terms"],
              ] as const
            ).map(([href, key]) => (
              <Link key={href} href={href} className={s.row}>
                <span className={s.tile} aria-hidden="true">
                  <Icon icon={FileText} />
                </span>
                <Label name={t(key)} />
                <Icon icon={ChevronRight} className={s.chev} />
              </Link>
            ))}
          </div>
        </section>

        {AUTH_ENABLED && <AccountRows />}

        <p className={s.note}>
          {billing ? (
            <Link href="/pricing">{t("common.auth.pricing")}</Link>
          ) : (
            t(CLOSED_BETA ? "app.settings.closedBeta" : "app.settings.beta")
          )}
        </p>
      </div>
      {voice && <VoiceTestDialog onClose={closeVoice} />}
    </AppPage>
  );
}
