import { notFound } from "next/navigation";
import { AUTH_ENABLED, BILLING_COPY } from "@/lib/auth";
import { DATA_TITLE } from "@/lib/legal";
import { DATA_PATH } from "@/lib/paths";
import { pageMetadata, type GenerateMetadata } from "@/lib/seo";
import { DataText } from "./DataText";
import { DataTrial } from "./DataTrial";

const metadata = pageMetadata({
  path: DATA_PATH,
  title: `${DATA_TITLE.en} – ${DATA_TITLE.de}`,
  description: "Where CleoCuts keeps your videos and projects, how they are protected and in which formats you get them.",
});

export const generateMetadata: GenerateMetadata = async (props, parent) =>
  BILLING_COPY ? metadata(props, parent) : { robots: { index: false } };

export default function DataPage() {
  if (!AUTH_ENABLED) notFound();
  return BILLING_COPY ? <DataText /> : <DataTrial />;
}
