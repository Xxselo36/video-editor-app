// /app/p/[jobId]: one project, by its status (features/project/ProjectPage).
import type { Metadata } from "next";
import { ProjectPage } from "@/features/project/ProjectPage";

// Its screen is the Vorschau in every status: the title is its heading
// (the client shows it in the UI language: PageTitle).
export const metadata: Metadata = { title: "Preview" };

export default async function Project({ params }: PageProps<"/app/p/[jobId]">) {
  const { jobId } = await params;
  return <ProjectPage key={jobId} jobId={jobId} />;
}
