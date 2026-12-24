import { LoaderCircle } from "lucide-react";
import { cx } from "./cx";

/** The ring that turns while something is on its way; with reduced motion it
 *  stands still. What waits is said beside it. */
export const Turning = ({ size, className }: { size: number; className?: string }) => (
  <LoaderCircle aria-hidden size={size} className={cx("shrink-0 motion-safe:animate-spin", className)} />
);
