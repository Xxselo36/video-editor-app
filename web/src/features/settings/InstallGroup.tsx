"use client";
/**
 * Einstellungen, "App aufs Handy": put CleoCuts on the home screen, so it
 * opens like an app, without the browser's bars. Phones and tablets only,
 * and not in the installed app itself (lib/installOffer).
 *
 *   iPhone / iPad  Safari's own steps (Apple's iPhone and iPad User
 *                  Guides, iOS 26 and iOS 18, the system's words in each
 *                  language): Share — behind ••• in iOS 26's compact tab
 *                  bar; on an iPad, then More —, "Add to Home Screen"
 *                  (or add it with "Edit Actions"), "Open as Web App"
 *                  left on, "Add". The app on the home screen keeps its
 *                  own storage (WebKit, by design): its project list
 *                  starts empty, with an account it asks for the sign-in
 *                  once.
 *   Chromium       the browser's install prompt as a button, once the
 *                  browser handed it over; gone when installed.
 *   otherwise      the browser menu's entry (Chrome's label today and
 *                  before; Firefox, Samsung Internet, or no prompt yet).
 *   an app's own   (Instagram, TikTok, …) can do neither: open the page
 *   browser        in Safari or Chrome first.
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
import { installOffer, isIOS, type InstallOffer } from "@/lib/installOffer";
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

/** A word at most this long goes whole into its symbol's run; of a longer
 *  one only the last two characters (a long word has no break inside
 *  anyway; a sentence in a script without spaces would not fit a phone's
 *  line). */
const GLUE_MAX = 12;

/**
 * `text` with its {name} placeholders as inline icons (aria-hidden: the
 * words around them name the button). Each symbol stays on the line of the
 * word it belongs to: the word before it (and the space between, made
 * unbreakable), the punctuation right after it, and in a script without
 * spaces the character after it, go into one unbreakable run — never a
 * symbol alone with its full stop, or at a line's start away from its word.
 */
export function withIcons(text: string, icons: Record<string, LucideIcon>): ReactNode {
  const parts = text.split(/(\{\w+\})/);
  const out: ReactNode[] = [];
  for (let i = 0; i < parts.length; i++) {
    const m = /^\{(\w+)\}$/.exec(parts[i]);
    const icon = m ? icons[m[1]] : undefined;
    if (!icon) {
      out.push(parts[i]);
      continue;
    }
    // The word before (out's last string) and what follows (the next part).
    const before = typeof out.at(-1) === "string" ? (out.pop() as string) : "";
    const lead = /(\S*)(\s?)$/u.exec(before)!;
    const word = lead[1].length > GLUE_MAX ? lead[1].slice(-2) : lead[1];
    out.push(before.slice(0, before.length - word.length - lead[2].length));
    // Punctuation right after it, and a letter only where no space comes
    // first (a particle in Japanese or Korean, never the next word).
    const after = parts[i + 1] ?? "";
    const glued = /^[^\s\p{L}\p{N}]*[\p{L}\p{N}]?/u.exec(after)![0];
    out.push(
      <span key={i} className={s.iconRun}>
        {word}
        {lead[2] ? "\u00a0" : null}
        <Icon icon={icon} size="1.05em" className={s.inlineIcon} />
        {glued}
      </span>,
    );
    parts[i + 1] = after.slice(glued.length);
  }
  return out;
}

type Step = { key: MessageKey; icons: Record<string, LucideIcon> };

/** Safari on an iPhone (iOS 26: Share behind ••• in the compact tab bar)
 *  and on an iPad (Share, then More), then the same two steps. */
const ADD: Step = { key: "app.settings.install.iosAdd", icons: { add: SquarePlus } };
const CONFIRM: Step = { key: "app.settings.install.iosConfirm", icons: {} };
const STEPS: Record<"ios" | "ipad", Step[]> = {
  ios: [{ key: "app.settings.install.iosShare", icons: { share: Share, more: Ellipsis } }, ADD, CONFIRM],
  ipad: [{ key: "app.settings.install.ipadShare", icons: { share: Share } }, ADD, CONFIRM],
};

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
        {(offer === "ios" || offer === "ipad") && (
          <>
            {/* role="list": Safari drops a list's semantics with its
                bullets (list-style: none), and VoiceOver reads the steps. */}
            <ol className={s.steps} role="list" data-testid="settings-install-ios" data-device={offer}>
              {STEPS[offer].map(({ key, icons }, i) => (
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
        {offer === "inapp" && (
          <p className={s.installText} data-testid="settings-install-inapp">
            {t("app.settings.install.inApp", { browser: isIOS(window) ? "Safari" : "Chrome" })}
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
