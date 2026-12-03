"use client";
/**
 * Einstellungen, "App aufs Handy": put CleoCuts on the home screen, so it
 * opens like an app, without the browser's bars. Phones and tablets only,
 * and not in the installed app itself (lib/installOffer).
 *
 *   iPhone / iPad  Safari's own steps (Apple's iPhone User Guide, iOS 26
 *                  and iOS 18, the system's words in each language):
 *                  Share — behind ••• in iOS 26's compact tab bar —,
 *                  "Add to Home Screen", "Add" ("Open as Web App" stays
 *                  on). The app on the home screen keeps its own storage
 *                  (WebKit, by design): its project list starts empty,
 *                  with an account it asks for the sign-in once.
 *   Chromium       the browser's install prompt as a button, once the
 *                  browser handed it over; gone when installed.
 *   otherwise      the browser menu's entry (Firefox, Samsung Internet,
 *                  or no prompt yet).
 *
 * Decided in the browser only (the server render shows nothing here).
 */
import { useSyncExternalStore, type ReactNode } from "react";
import { Check, Ellipsis, EllipsisVertical, Share, Smartphone, SquarePlus, type LucideIcon } from "lucide-react";
import { Button, PRESS } from "@/components/ui/Button";
import { cx } from "@/components/ui/cx";
import { Icon } from "@/components/ui/Icon";
import { useT } from "@/i18n";
import type { MessageKey } from "@/i18n/messages/en";
import { AUTH_ENABLED } from "@/lib/auth";
import { installOffer, type InstallOffer } from "@/lib/installOffer";
import { getInstallState, promptInstall, subscribeInstall } from "@/lib/installPrompt";
import { Group, Label } from "./parts";
import s from "./settings.module.css";

function useInstallOffer(): InstallOffer {
  return useSyncExternalStore(
    subscribeInstall,
    () => installOffer(window, getInstallState()),
    // The server render, and the hydration: nothing (it knows no device).
    () => "none",
  );
}

/** `text` with its {name} placeholders as inline icons (aria-hidden: the
 *  words around them name the button). */
function withIcons(text: string, icons: Record<string, LucideIcon>): ReactNode {
  return text.split(/(\{\w+\})/).map((part, i) => {
    const m = /^\{(\w+)\}$/.exec(part);
    const icon = m ? icons[m[1]] : undefined;
    return icon ? <Icon key={i} icon={icon} size="1.05em" className={s.inlineIcon} /> : part;
  });
}

const IOS_STEPS: { key: MessageKey; icons: Record<string, LucideIcon> }[] = [
  { key: "app.settings.install.iosShare", icons: { share: Share, more: Ellipsis } },
  { key: "app.settings.install.iosAdd", icons: { add: SquarePlus } },
  { key: "app.settings.install.iosConfirm", icons: {} },
];

const TITLE_ID = "settings-install-h";

/** "App installieren": the browser's prompt. The button is gone as soon as
 *  it is tapped (a prompt is used once): afterwards the focus goes to the
 *  group's title, not lost to the page. */
async function install() {
  await promptInstall();
  requestAnimationFrame(() => {
    const at = document.activeElement;
    if (at && at !== document.body) return;
    document.getElementById(TITLE_ID)?.focus({ preventScroll: true });
  });
}

export function InstallGroup() {
  const t = useT();
  const offer = useInstallOffer();
  if (offer === "none") return null;
  return (
    <Group id={TITLE_ID} title={t("app.settings.install")} testId="settings-install" focusable>
      <div className={s.install} data-offer={offer}>
        <span className={s.tile} aria-hidden="true">
          <Icon icon={Smartphone} />
        </span>
        <Label name={t("app.settings.install.lead")} sub={t("app.settings.install.leadSub")} />
        {offer === "ios" && (
          <>
            <ol className={s.steps} data-testid="settings-install-ios">
              {IOS_STEPS.map(({ key, icons }, i) => (
                <li key={key}>
                  <span className={s.stepNo} aria-hidden="true">
                    {i + 1}
                  </span>
                  <span className={s.stepText}>{withIcons(t(key), icons)}</span>
                </li>
              ))}
            </ol>
            <p className={s.installNote}>
              {t(AUTH_ENABLED ? "app.settings.install.iosNoteAccount" : "app.settings.install.iosNote")}
            </p>
          </>
        )}
        {offer === "prompt" && (
          <div className={s.installAction}>
            <Button
              size="md"
              className={cx(PRESS, "min-h-11 touch-manipulation select-none")}
              onClick={() => void install()}
              data-testid="settings-install-button"
            >
              {t("app.settings.install.button")}
            </Button>
          </div>
        )}
        {offer === "menu" && (
          <p className={s.installText} data-testid="settings-install-menu">
            {withIcons(t("app.settings.install.menu"), { menu: EllipsisVertical })}
          </p>
        )}
        {offer === "installed" && (
          <p className={s.installText} role="status" data-testid="settings-install-done">
            <Icon icon={Check} className={s.doneIcon} /> {t("app.settings.install.done")}
          </p>
        )}
      </div>
    </Group>
  );
}
