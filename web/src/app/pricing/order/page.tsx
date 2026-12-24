import { notFound } from "next/navigation";
import { SiteFooter } from "@/components/site/SiteFooter";
import { OrderRoute } from "@/features/order/OrderRoute";
import { AUTH_ENABLED } from "@/lib/auth";

// Not in search results (next.config.ts) and without a title of its own here:
// while nothing is sold there is no such page, and nothing says there will be.
export default function OrderPage() {
  if (!AUTH_ENABLED) notFound();
  return (
    <>
      <OrderRoute />
      <SiteFooter />
    </>
  );
}
