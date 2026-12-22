"use client";
/**
 * Under the title of the Vorschau: until when the project can be edited,
 * and how long its finished video stays (features/jobs/deadlines picks
 * and words them; none while the storage rule is off). The last days in
 * orange.
 */
import { CalendarClock, Film, Pencil } from "lucide-react";
import { Icon } from "@/components/ui/Icon";
import { Sentences } from "@/components/ui/Sentences";
import { useLang, useT } from "@/i18n";
import { deadlineText, isSoon, type Deadline } from "@/features/jobs/deadlines";
import s from "./preview.module.css";

const ICONS = { edit: Pencil, editDays: Pencil, gone: CalendarClock, video: Film } as const;

export function Dates({ dates }: { dates: Deadline[] }) {
  const t = useT();
  const lang = useLang();
  if (dates.length === 0) return null;
  return (
    <ul className={s.dates} data-testid="preview-dates">
      {dates.map((d) => (
        <li key={d.kind} data-kind={d.kind} data-soon={isSoon(d) || undefined}>
          <Icon icon={ICONS[d.kind]} size={14} />
          <span>
            <Sentences parts={deadlineText(d, t, lang, "video")} />
          </span>
        </li>
      ))}
    </ul>
  );
}
