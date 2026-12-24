import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { AUTH_ENABLED } from "@/lib/auth";
import { AccountDeletedView } from "@/components/auth/AccountDeletedView";

// Not a search result. The root title template adds " · CleoCuts".
export const metadata: Metadata = { title: "Account deleted", robots: { index: false, follow: false } };

export default function AccountDeletedPage() {
  if (!AUTH_ENABLED) notFound();
  return <AccountDeletedView />;
}
