import { notFound } from "next/navigation";
import { AUTH_ENABLED } from "@/lib/auth";
import { WithdrawPage } from "@/features/contract/WithdrawPage";

// As app/withdraw, for the one order that `?order=` names (lib/paths).
export default function Page() {
  if (!AUTH_ENABLED) notFound();
  return <WithdrawPage />;
}
