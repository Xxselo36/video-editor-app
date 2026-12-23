import type { ComponentProps } from "react";
import { Button } from "./Button";
import { cx } from "./cx";
import { Turning } from "./Turning";

/** A Button whose answer takes a moment: while it is `busy` it keeps its words
 *  and its place, a ring turns at its end, and a tap does nothing. (One that
 *  sends a form: the form has to let the second time go by.) */
export function BusyButton({ busy = false, className, onClick, children, ...rest }: ComponentProps<typeof Button> & { busy?: boolean }) {
  return (
    <Button
      className={cx("relative inline-flex items-center justify-center gap-2 touch-manipulation select-none", className)}
      aria-disabled={busy || undefined}
      onClick={busy ? undefined : onClick}
      {...rest}
    >
      {children}
      {busy && (
        <span className="absolute inset-y-0 right-[18px] grid place-items-center">
          <Turning size={20} />
        </span>
      )}
    </Button>
  );
}
