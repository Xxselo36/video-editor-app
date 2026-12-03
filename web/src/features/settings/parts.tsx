/**
 * The pieces every group of Einstellungen is built from (./SettingsPage,
 * ./DeleteAll): a group with its title over a card of rows, a row's label
 * (a name, a line under it), a voice command in its quotes and colour.
 */
import type { ReactNode } from "react";
import { useT } from "@/i18n";
import s from "./settings.module.css";

export function Group({
  id,
  title,
  children,
  testId,
  focusable = false,
}: {
  id: string;
  title: string;
  children: ReactNode;
  testId?: string;
  /** The title can take the focus (a row of it gone, ./DeleteAll). */
  focusable?: boolean;
}) {
  return (
    <section className={s.group} aria-labelledby={id} data-testid={testId}>
      <h2 id={id} className={s.groupTitle} tabIndex={focusable ? -1 : undefined}>
        {title}
      </h2>
      <div className={s.card}>{children}</div>
    </section>
  );
}

export function Label({ name, sub, subTestId }: { name: ReactNode; sub?: ReactNode; subTestId?: string }) {
  return (
    <span className={s.label}>
      <span className={s.name}>{name}</span>
      {sub && (
        <span className={s.sub} data-testid={subTestId}>
          {sub}
        </span>
      )}
    </span>
  );
}

/** The spoken commands: never translated, their colour fixed
 *  (globals.css --cmd-*, cleocuts-brand). */
export type CmdId = "start" | "cut" | "keep" | "finish" | "stop" | "go";

export const CMD_PHRASE: Record<CmdId, string> = {
  start: "Cleo start",
  cut: "Cleo cut",
  keep: "Cleo keep",
  finish: "Cleo finish",
  stop: "Cleo stop",
  go: "Cleo go",
};

/** A command in the language's quotation marks, marked English (it is
 *  said in English in every language, and screen readers say it so) and
 *  kept from a page translator. */
export function Cmd({ id }: { id: CmdId }) {
  const t = useT();
  const [before, after = ""] = t("app.settings.cmd").split("{cmd}");
  return (
    <span className={s.cmdWord}>
      {before}
      <span lang="en" translate="no">
        {CMD_PHRASE[id]}
      </span>
      {after}
    </span>
  );
}
