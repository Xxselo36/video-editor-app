// /app/admin: the owner's dashboard (features/admin/AdminPage). Not in any
// menu: Einstellungen leads there, for the owner alone.
import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { AUTH_ENABLED } from "@/lib/auth";
import { AdminPage } from "@/features/admin/AdminPage";

export const metadata: Metadata = { title: "Admin" };

// Behind the /app sign-in gate (app/app/layout.tsx). Without accounts there
// is no owner, and no such page.
export default function Admin() {
  if (!AUTH_ENABLED) notFound();
  return <AdminPage />;
}
