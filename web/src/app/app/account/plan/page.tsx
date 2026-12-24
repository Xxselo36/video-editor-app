import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { ChangeRoute } from "@/features/order/ChangeRoute";
import { AUTH_ENABLED } from "@/lib/auth";

export const metadata: Metadata = { title: "Account" };

// Outside the (shell) group, as the order pages below it, which have no
// shell: this one brings its own. Behind the /app sign-in gate.
export default function ChangePlanPage() {
  if (!AUTH_ENABLED) notFound();
  return <ChangeRoute />;
}
