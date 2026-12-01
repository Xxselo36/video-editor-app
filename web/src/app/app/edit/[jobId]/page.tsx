// /app/edit/[jobId]: the editor (features/editor/EditorRoute picks v1 or v2).
import type { Metadata } from "next";
import { RouteTitle } from "@/components/DocumentTitle";
import { EditorRoute } from "@/features/editor/EditorRoute";

export const metadata: Metadata = { title: "Editor" };

export default async function Edit({ params }: PageProps<"/app/edit/[jobId]">) {
  const { jobId } = await params;
  return (
    <>
      {/* The editor has no heading: the word "Editor" in the UI language. */}
      <RouteTitle k="site.footer.editor" />
      <EditorRoute key={jobId} jobId={jobId} />
    </>
  );
}
