import { notFound } from "next/navigation";
import { AUTH_ENABLED } from "@/lib/auth";
import { WithdrawPage } from "@/features/contract/WithdrawPage";

// As app/cancel: open to everybody while plans are sold, no page otherwise.
export default function Page() {
  if (!AUTH_ENABLED) notFound();
  return <WithdrawPage />;
}
