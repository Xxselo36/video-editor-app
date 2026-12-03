import type { Metadata } from "next";
import { AUTH_ENABLED } from "@/lib/auth";
import { AppGate } from "@/components/auth/AppGate";
import { SiteFooter } from "@/components/site/SiteFooter";
import { UploadPaywall } from "@/features/upload/UploadPaywall";
import { AppFlags } from "@/components/AppFlags";
import { InstallPromptCapture } from "@/components/InstallPromptCapture";

// The editor, library and account are private tools: never in search
// results. robots.ts lets crawlers in so that they read this noindex.
// Each screen sets its own title (and its tab title in the UI language,
// components/DocumentTitle).
export const metadata: Metadata = {
  // A plain string would drop the root "%s · CleoCuts" template for the
  // library and account pages below; restate it.
  title: { default: "Editor", template: "%s · CleoCuts" },
  robots: { index: false, follow: false },
};

// /app, /app/new, /app/p/[jobId], /app/edit/[jobId], /app/library,
// /app/account. With accounts off the gate adds
// nothing: the editor stays open to everyone, exactly as in the beta.
// The legal footer sits below every app screen (and below the sign-in
// gate), so imprint and privacy are always one click away. Einstellungen
// hides it while its "Rechtliches" group shows the same links
// (app/globals.css, data-legal-links).
export default function AppLayout({ children }: { children: React.ReactNode }) {
  return (
    <>
      {AUTH_ENABLED ? <AppGate>{children}</AppGate> : children}
      {/* ?editor= / ?captions= opt-ins (per browser) from any /app URL. */}
      <AppFlags />
      {/* An upload refused for billing (402) asks for a plan on any route. */}
      <UploadPaywall />
      {/* The browser's install prompt, kept for Einstellungen' "App installieren". */}
      <InstallPromptCapture />
      <SiteFooter />
    </>
  );
}
