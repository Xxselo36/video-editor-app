"use client";
// The plan dialog of an upload billing refused (402), on whatever /app
// route the user is when the answer comes (uploadManager). Its own chunk
// (most visits never see it), fetched once the page is up, so that a
// deploy meanwhile can't take it away; accounts off: never fetched.
import dynamic from "next/dynamic";
import { useEffect } from "react";
import { AUTH_ENABLED } from "@/lib/auth";
import { dismissPaywall, usePaywall } from "./uploadState";

// (One import() for both: a second one is a chunk of its own to the bundler.)
const load = () => import("@/components/billing/PaywallDialog").then((m) => m.PaywallDialog);
const PaywallDialog = dynamic(load, { ssr: false });

export function UploadPaywall() {
  const paywall = usePaywall();
  useEffect(() => {
    if (AUTH_ENABLED) load().catch(() => {});
  }, []);
  return paywall ? <PaywallDialog paywall={paywall} onClose={dismissPaywall} /> : null;
}
