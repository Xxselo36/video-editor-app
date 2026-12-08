import type { Metadata, Viewport } from "next";
import "./globals.css";
import { AUTH_ENABLED } from "@/lib/auth";
import { AuthProvider } from "@/components/auth/AuthProvider";
import { ERROR_REPORTING_ENABLED } from "@/lib/errorReporting";
import { ErrorReporting } from "@/components/ErrorReporting";
import { ANALYTICS_ENABLED } from "@/lib/analytics";
import { AnalyticsMount } from "@/components/AnalyticsMount";
import { SharedClientCode } from "@/components/SharedClientCode";
import { LANG_INIT_SCRIPT } from "@/i18n/langs";
import { CHUNK_RETRY_SCRIPT } from "@/lib/chunkScripts";
import { SITE_DESCRIPTION, SITE_NAME, SITE_TITLE, SITE_URL, TITLE_TEMPLATE } from "@/lib/site";

// No web fonts: the UI uses the system font stack (globals.css), the
// Geist fonts were preloaded on every page without being used.

export const metadata: Metadata = {
  // Pages set a short title of their own ("Privacy"); the template makes
  // it "Privacy · CleoCuts" (and the client the same in the UI language,
  // components/DocumentTitle). The landing sets a whole title.
  title: { default: SITE_TITLE, template: TITLE_TEMPLATE },
  description: SITE_DESCRIPTION,
  applicationName: SITE_NAME,
  metadataBase: new URL(SITE_URL),
  // The share card of pages without their own (the app, the sign-in
  // pages). No og:url here: inherited, it would name every page the
  // homepage. The public pages set theirs (lib/seo.ts).
  openGraph: {
    title: SITE_TITLE,
    description: SITE_DESCRIPTION,
    siteName: SITE_NAME,
    type: "website",
    locale: "en_US",
  },
  twitter: {
    card: "summary_large_image",
    title: SITE_TITLE,
    description: SITE_DESCRIPTION,
  },
};

export const viewport: Viewport = {
  themeColor: "#0b0a10",
  colorScheme: "dark",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    // lang is set before the first paint by LANG_INIT_SCRIPT (the one the
    // URL fixes on /de, else the stored or the browser's language) — hence
    // suppressHydrationWarning. Static "en" here keeps every route static
    // (langs.ts LANG_INIT_SCRIPT says why).
    <html lang="en" className="h-full antialiased" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: LANG_INIT_SCRIPT }} />
        {/* A chunk that fails before the runtime waits for it still
            fails the screen, never leaves it loading (lib/chunkScripts). */}
        <script dangerouslySetInnerHTML={{ __html: CHUNK_RETRY_SCRIPT }} />
      </head>
      <body className="min-h-full flex flex-col">
        {/* One shared copy of the i18n runtime and next/link (see the file). */}
        <SharedClientCode />
        {/* Accounts (Clerk) only when configured — otherwise no provider
            and no Clerk code at all, exactly like the anonymous beta. */}
        {AUTH_ENABLED ? <AuthProvider>{children}</AuthProvider> : children}
        {/* Browser error reports only with NEXT_PUBLIC_SENTRY_DSN. */}
        {ERROR_REPORTING_ENABLED && <ErrorReporting />}
        {/* Cookieless analytics only with NEXT_PUBLIC_ANALYTICS_PROVIDER. */}
        {ANALYTICS_ENABLED && <AnalyticsMount />}
      </body>
    </html>
  );
}
