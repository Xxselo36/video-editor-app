import { notFound } from "next/navigation";
import { SiteFooter } from "@/components/site/SiteFooter";
import { OrderRoute } from "@/features/order/OrderRoute";
import { AUTH_ENABLED } from "@/lib/auth";
import { PLAN_PAGES } from "@/lib/paths";

export const dynamicParams = false;
export const generateStaticParams = () => PLAN_PAGES;

// As app/pricing/order: nothing here says that plans are sold.
export default async function OrderPage({ params }: PageProps<"/pricing/order/[plan]">) {
  if (!AUTH_ENABLED) notFound();
  const { plan } = await params;
  return (
    <>
      <OrderRoute plan={plan} />
      <SiteFooter />
    </>
  );
}
