"use client";
/**
 * After an export: what is left to do until it is posted, as three steps
 * (owner, Dec 27: a list of buttons that all looked alike said nothing at
 * first sight).
 *
 *   1  save the video     iPhone: into Photos through the share sheet (a
 *                         web page can't write there itself, and a
 *                         download lands in Files); else a download
 *   2  copy the text      the post text, whole and editable, and its copy
 *   3  post               opens TikTok, Instagram, YouTube, WhatsApp:
 *                         on a phone the app, on a computer the upload page
 *
 * Only the step that is next has the violet button; a step done has a
 * green check, and can be done again.
 */
import { Check } from "lucide-react";
import type { ReactNode } from "react";
import { Icon } from "@/components/ui/Icon";
import s from "./steps.module.css";

/** Which step is next: the first one not done. */
export function nextStep(o: { saved: boolean; copied: boolean; hasText: boolean }): 1 | 2 | 3 {
  if (!o.saved) return 1;
  return o.hasText && !o.copied ? 2 : 3;
}

export function Steps({ children }: { children: ReactNode }) {
  return (
    <ol className={s.steps} data-testid="done-steps">
      {children}
    </ol>
  );
}

export function Step({
  n,
  title,
  meta,
  done = false,
  next,
  children,
}: {
  n: 1 | 2 | 3;
  title: ReactNode;
  /** Beside the title, muted. */
  meta?: ReactNode;
  done?: boolean;
  /** This one is next. */
  next: boolean;
  children: ReactNode;
}) {
  return (
    <li className={s.step} data-testid={`done-step-${n}`} data-done={done || undefined} data-next={next || undefined}>
      <span className={s.mark} aria-hidden>
        {done ? <Icon icon={Check} size={16} /> : n}
      </span>
      <div className={s.body}>
        <div className={s.head}>
          <h2 className={s.name}>{title}</h2>
          {meta}
        </div>
        {children}
      </div>
    </li>
  );
}
