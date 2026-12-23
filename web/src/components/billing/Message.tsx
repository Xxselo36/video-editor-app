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
import type { LucideIcon } from "lucide-react";
import { CONTROL_TOUCH } from "@/components/EmptyState";
import { BusyButton } from "@/components/ui/BusyButton";
import { buttonClass } from "@/components/ui/Button";
import { cx } from "@/components/ui/cx";
import { FieldError } from "@/components/ui/FieldError";
import { Icon } from "@/components/ui/Icon";
import { Turning } from "@/components/ui/Turning";
import { Unbroken } from "./Unbroken";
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

type Sign =
  /** warn: something waits; good; bad: it didn't work; calm: it doesn't go
   *  right now, and nothing is wrong. */
  | { tone: "warn" | "good" | "bad" | "calm"; icon: LucideIcon }
  /** We are at it. */
  | { tone: "work"; icon?: undefined };

/** The sign above a message's title. */
export const Tile = ({ tone, icon }: Sign) => (
  <span className={s.tile} data-tone={tone} aria-hidden="true">
    {tone === "work" ? <Turning size={24} /> : <Icon icon={icon} size={24} />}
  </span>
);

export function Message({
  title,
  lang,
  children,
  ...sign
}: Sign & {
  title: ReactNode;
  /** What its words are written in, where that isn't the page's language. */
  lang?: string;
  /** The sentence (Say), and below it what can be done. */
  children: ReactNode;
}) {
  const { as: Title, id } = use(Titled);
  return (
    <div lang={lang}>
      <Tile {...sign} />
      <Title id={id} className={s.title}>
        {title}
      </Title>
      {children}
    </div>
  );
}

const kept = (words: ReactNode) => (typeof words === "string" ? <Unbroken>{words}</Unbroken> : words);
export const Say = ({ children }: { children: ReactNode }) => <p className={s.say}>{kept(children)}</p>;
/** A sentence below the button. */
export const After = ({ children }: { children: ReactNode }) => <p className={s.after}>{kept(children)}</p>;

/** The one button of a message, for a link too: filled where it is the view's
 *  main action, tinted where a page only sends people on. */
export const actionClass = (variant: "primary" | "tint") =>
  cx(buttonClass(variant, "lg"), CONTROL_TOUCH, s.action);
export const ActionButton = ({ className, ...rest }: ComponentProps<typeof BusyButton>) => (
  <BusyButton size="lg" className={cx(s.action, className)} {...rest} />
);
/** A quieter way on, below the button. */
export const OTHER = cx(CONTROL_TOUCH, s.link, s.other);
export const LINK = s.link;

/** What went wrong with a click, right below its button, while there is
 *  something to say. An alert, and in view: on a phone the button can be the
 *  last thing on the screen. */
export function ClickFailed({ className, ...rest }: Omit<ComponentProps<typeof FieldError>, "ref" | "role">) {
  const ref = useRef<HTMLParagraphElement>(null);
  useEffect(() => ref.current?.scrollIntoView({ block: "nearest" }), []);
  return <FieldError ref={ref} role="alert" className={cx("mt-2.5", className)} {...rest} />;
}
