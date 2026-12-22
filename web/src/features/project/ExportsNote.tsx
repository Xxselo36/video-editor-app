"use client";
/**
 * How often a video can still be exported, said where it is exported
 * (the Vorschau, the editor's export sheet). The words are
 * exportsInfo.exportLine's:
 *
 *   left  "Noch 2 von 3 Exporten", its figures set off
 *   last  "Letzter Export für dieses Video." in orange, then what to do first
 *   none  a box of its own in place of Exportieren: all used, and the way
 *         to a new version
 */
import { TriangleAlert } from "lucide-react";
import { cx } from "@/components/ui/cx";
import { Icon } from "@/components/ui/Icon";
import { useLang } from "@/i18n";
import { sentenceGap } from "@/lib/i18n/sentences";
import { aroundFigures, type ExportLine } from "./exportsInfo";
import s from "./exportsNote.module.css";

export function ExportsNote({ line, id, className }: { line: ExportLine; id?: string; className?: string }) {
  const lang = useLang();
  if (line.kind === "none") {
    return (
      <div id={id} className={cx(s.box, className)} data-testid="exports-note" data-kind="none">
        <Icon icon={TriangleAlert} size={20} className={s.boxIcon} />
        <div>
          <p className={s.boxTitle}>{line.text}</p>
          <p className={s.boxText}>{line.hint}</p>
        </div>
      </div>
    );
  }
  const [before, figures, after] = line.kind === "left" ? aroundFigures(line.text) : ["", line.text, ""];
  return (
    <p id={id} className={cx(s.line, className)} data-testid="exports-note" data-kind={line.kind}>
      {/* (a line breaks between the two sentences, not inside one) */}
      <span className={s.sentence}>
        {before}
        <b>{figures}</b>
        {after}
      </span>
      {line.hint && (
        <>
          {sentenceGap(lang)}
          <span className={s.sentence}>{line.hint}</span>
        </>
      )}
    </p>
  );
}
