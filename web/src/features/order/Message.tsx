"use client";
/**
 * One message with its icon and its ways on, alone on a page where an order
 * page can't stand (MessagePage) or in the card on top of the account
 * (MessageCard). Which of the two it is in says how its title counts; the
 * message is the same.
 */
import {
  createContext,
  use,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  type ComponentProps,
  type ReactNode,
} from "react";
import { CircleAlert, LoaderCircle, type LucideIcon } from "lucide-react";
import { CONTROL_TOUCH } from "@/components/EmptyState";
import { buttonClass } from "@/components/ui/Button";
import { cx } from "@/components/ui/cx";
import { Icon } from "@/components/ui/Icon";
import s from "./message.module.css";

/** How a message's title counts, and the name it gives what it is in. */
const Titled = createContext<{ as: "h1" | "h2"; id?: string }>({ as: "h1" });

/** `instead`: it took the place of what somebody was at: reading begins
 *  here. */
export function MessagePage({ instead = false, children }: { instead?: boolean; children: ReactNode }) {
  const ref = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!instead) return;
    ref.current?.focus({ preventScroll: true });
    window.scrollTo({ top: 0, behavior: "instant" });
  }, [instead]);
  return (
    <main ref={ref} tabIndex={-1} className={cx("phase-fade", s.page)}>
      {children}
    </main>
  );
}

/** What it says changes while somebody looks at it: a live region, which
 *  stays while its messages come and go. When the button that had the focus
 *  went with its message, the card takes it. */
export function MessageCard({ className, children }: { className?: string; children: ReactNode }) {
  const id = useId();
  const ref = useRef<HTMLElement>(null);
  const inside = useRef(false);
  useLayoutEffect(() => {
    if (inside.current && !ref.current?.contains(document.activeElement)) ref.current?.focus({ preventScroll: true });
  });
  return (
    <section
      ref={ref}
      tabIndex={-1}
      aria-live="polite"
      aria-labelledby={id}
      className={cx(s.card, className)}
      onFocus={() => {
        inside.current = true;
      }}
      onBlur={() => {
        inside.current = false;
      }}
      data-testid="message-card"
    >
      <Titled value={{ as: "h2", id }}>{children}</Titled>
    </section>
  );
}

export function Message({
  icon,
  tone,
  title,
  lang,
  children,
}: {
  icon: LucideIcon;
  /** warn: something waits; good; bad: it didn't work; work: we are at it;
   *  calm: it doesn't go right now, and nothing is wrong. */
  tone: "warn" | "good" | "bad" | "work" | "calm";
  title: ReactNode;
  /** What its words are written in, where that isn't the page's language. */
  lang?: string;
  /** The sentence (Say), and below it what can be done. */
  children: ReactNode;
}) {
  const { as: Title, id } = use(Titled);
  return (
    <div lang={lang}>
      <span className={s.tile} data-tone={tone}>
        <Icon icon={icon} size={24} className={icon === LoaderCircle ? s.turning : undefined} />
      </span>
      <Title id={id} className={s.title}>
        {title}
      </Title>
      {children}
    </div>
  );
}

export const Say = ({ children }: { children: ReactNode }) => <p className={s.say}>{children}</p>;
/** A sentence below the button. */
export const After = ({ children }: { children: ReactNode }) => <p className={s.after}>{children}</p>;

/** The one button of a message, for a link too: filled where it is the view's
 *  main action, tinted where a page only sends people on. */
export const actionClass = (variant: "primary" | "tint") =>
  cx(buttonClass(variant, "lg"), CONTROL_TOUCH, s.action);
/** A quieter way on, below the button. */
export const OTHER = cx(CONTROL_TOUCH, s.link, s.other);
export const LINK = s.link;

/** A button that waits for an answer keeps its words and its place, and a
 *  second tap does nothing. */
export function ActionButton({
  variant = "primary",
  busy = false,
  onClick,
  children,
}: {
  variant?: "primary" | "tint";
  busy?: boolean;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      className={actionClass(variant)}
      aria-disabled={busy || undefined}
      onClick={busy ? undefined : onClick}
    >
      {children}
      {busy && <Turning />}
    </button>
  );
}

/** The ring at the end of a button that waits (the button is `relative`). */
export const Turning = () => (
  <span className={s.waiting} aria-hidden="true">
    <LoaderCircle size={20} className={s.turning} />
  </span>
);

/** What is wrong, as the app's fields say it (components/ui/TextField). */
export function Wrong({ className, children, ...rest }: ComponentProps<"p">) {
  return (
    <p className={cx(s.wrong, className)} {...rest}>
      <Icon icon={CircleAlert} size={15} />
      <span>{children}</span>
    </p>
  );
}

/** … with a click, right below its button. An alert, and in view: on a phone
 *  the button can be the last thing on the screen. */
export function ClickFailed({ said, lang }: { said: string | null; lang: string }) {
  const ref = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    if (said) ref.current?.scrollIntoView({ block: "nearest" });
  }, [said]);
  return (
    said && (
      <Wrong ref={ref} role="alert" lang={lang} className={s.below}>
        {said}
      </Wrong>
    )
  );
}
