import { notFound } from "next/navigation";
import { AUTH_ENABLED } from "@/lib/auth";
import { CancelPage } from "@/features/contract/CancelPage";

// Open to everybody while plans are sold, and no page otherwise: whether they
// are is the server's answer, so the view decides. No title or description
// of its own here: without plans this HTML must not speak of contracts. (Not
// for search engines: the header next.config.ts sends with it.)
export default function Page() {
  if (!AUTH_ENABLED) notFound();
  return <CancelPage />;
}
