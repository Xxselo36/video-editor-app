import type { ComponentProps } from "react";
import { CircleAlert } from "lucide-react";
import { cx } from "./cx";
import { Icon } from "./Icon";

/** What is wrong, in the app's one look for it: with a field, below it, or
 *  with a click, below its button. `role="alert"` where nothing else says it
 *  (the focus goes elsewhere, or stays). */
export function FieldError({ className, children, ...rest }: ComponentProps<"p">) {
  return (
    <p className={cx("flex gap-1.5 text-[13px]/[1.45] font-medium text-[var(--danger)]", className)} {...rest}>
      <Icon icon={CircleAlert} size={15} className="mt-0.5" />
      <span className="min-w-0 [overflow-wrap:anywhere]">{children}</span>
    </p>
  );
}
