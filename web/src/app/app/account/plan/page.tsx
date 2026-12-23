import type { Metadata } from "next";
import { Suspense } from "react";
import { notFound } from "next/navigation";
import { ChangeRoute } from "@/features/order/ChangeRoute";
import { SaleUnknown } from "@/features/order/SaleUnknown";
import { AUTH_ENABLED } from "@/lib/auth";

export const metadata: Metadata = { title: "Account" };

// Outside the (shell) group: its second step is a page without the shell, and
// the first one brings its own. Behind the /app sign-in gate.
export default function ChangePlanPage() {
  if (!AUTH_ENABLED) notFound();
  return (
    <Suspense fallback={<SaleUnknown />}>
      <ChangeRoute />
    </Suspense>
  );
}
