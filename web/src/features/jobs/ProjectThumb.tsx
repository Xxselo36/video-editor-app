"use client";
/**
 * A project's picture, for its row on Projekte and (while Cleo works on
 * it) its Vorschau: this device's own (the upload's first frame, in
 * memory while the page that picked it is open), else the export's
 * thumbnail, else the analysis' poster, else none (a plain surface). One
 * that doesn't load gives way to the next. Never for an expired project.
 */
import { useState } from "react";
import { useMediaUrl } from "@/lib/api";
import { useLocalThumb } from "@/features/upload/uploadState";
import type { Project } from "./projects";

export function ProjectThumb({
  p,
  className,
  testId,
}: {
  p: Pick<Project, "id" | "state" | "hasOutput" | "hasPoster">;
  className: string;
  /** `${testId}-thumb` on the picture, `${testId}-nothumb` without one. */
  testId: string;
}) {
  const local = useLocalThumb(p.id);
  const gone = p.state === "expired";
  const thumbnail = useMediaUrl(p.id, "thumbnail");
  const poster = useMediaUrl(p.id, "poster");
  const [failed, setFailed] = useState<readonly string[]>([]);
  const src =
    [local, !gone && p.hasOutput ? thumbnail : null, !gone && p.hasPoster ? poster : null].find(
      (u): u is string => Boolean(u) && !failed.includes(u!),
    ) ?? null;
  return src ? (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      src={src}
      alt=""
      loading="lazy"
      decoding="async"
      data-testid={`${testId}-thumb`}
      className={className}
      onError={() => setFailed((f) => [...f, src])}
    />
  ) : (
    <span className={className} data-testid={`${testId}-nothumb`} />
  );
}
