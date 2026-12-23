"use client";
/**
 * window.__selling: the calls of the order page, the forms and the owner's
 * list, as those pages make them (sign-in, CORS and all). The text is what
 * the pages would go by: is anything for sale, who is signed in, which ways
 * out of a contract are shown.
 */
import { useEffect } from "react";
import * as owner from "@/features/admin/contracts";
import { refreshMe, useBillingConfig, useForSale, useMe } from "@/lib/account";
import { authHeaders } from "@/lib/api";
import { newToken } from "@/lib/selling/ask";
import * as forms from "@/lib/selling/forms";
import * as orders from "@/lib/selling/orders";
import { getTerms } from "@/lib/selling/terms";
import { useWaysOut } from "@/lib/selling/waysOut";

const calls = { ...orders, ...forms, ...owner, authHeaders, getTerms, newToken, refreshMe };

declare global {
  interface Window {
    __selling?: typeof calls;
  }
}

export default function SellingCalls() {
  const config = useBillingConfig();
  const forSale = useForSale();
  const { me } = useMe();
  const ways = useWaysOut();
  useEffect(() => {
    window.__selling = calls;
  }, []);
  return (
    <pre data-testid="selling-state">
      {JSON.stringify({ forSale, sale: config?.sale ?? null, user: me?.user?.id ?? null, ways }, null, 1)}
    </pre>
  );
}
