import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { ChangeRoute } from "@/features/order/ChangeRoute";
import { AUTH_ENABLED } from "@/lib/auth";
import { PLAN_PAGES } from "@/lib/paths";

export const metadata: Metadata = { title: "Account" };
export const dynamicParams = false;
export const generateStaticParams = () => PLAN_PAGES;

export default async function ChangeOrderPage({ params }: PageProps<"/app/account/plan/[plan]">) {
  if (!AUTH_ENABLED) notFound();
  const { plan } = await params;
  return <ChangeRoute plan={plan} />;
}
