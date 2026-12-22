"use client";
/**
 * The post text of an export (UX11): the AI caption and hashtags,
 * editable (saved on blur), Copy; no regenerate (G7). The screen after an
 * export, phones and computers alike (a phone's "Text kopieren" beside
 * Teilen). The text is the caller's (`text`, `onText`: a new export
 * starts it over). While it is the AI's, unedited, a quiet label under
 * the field says so (EU AI Act, Art. 50): never part of what is copied,
 * and gone once the words are the user's.
 */
import { Check, Copy } from "lucide-react";
import { useRef, useState } from "react";
import { PRESS } from "@/components/ui/Button";
import { cx } from "@/components/ui/cx";
import { Icon } from "@/components/ui/Icon";
import { useT } from "@/i18n";
import type { JobStatus } from "@/features/jobs/types";
import { saveSocialCaption } from "../projectApi";

/** The AI's caption and its hashtags ("" without any). */
function aiPostText(job: JobStatus): string {
  const tags = (job.social_hashtags ?? []).map((h) => `#${h.replace(/^#/, "")}`).join(" ");
  return [job.social_caption ?? "", tags].filter(Boolean).join("\n\n");
}

/** The text the field starts with: the user's edit, else the AI's. */
export function initialPostText(job: JobStatus): string {
  return job.social_caption_edited ?? aiPostText(job);
}

export function PostText({ job, text: post, onText }: { job: JobStatus; text: string; onText: (text: string) => void }) {
  const t = useT();
  const savedPost = useRef(post);
  const [postState, setPostState] = useState<"idle" | "saving" | "saved" | "failed">("idle");
  // Copied since the last edit: its own state, so the save that the tap
  // on Kopieren starts (the field loses the focus) doesn't take it back.
  const [copied, setCopied] = useState(false);
  const byAi = post !== "" && post === aiPostText(job);
  const savePost = () => {
    if (post === savedPost.current) return;
    const text = post;
    setPostState("saving");
    saveSocialCaption(job.id, text)
      .then(() => {
        savedPost.current = text;
        setPostState("saved");
      })
      .catch(() => setPostState("failed"));
  };
  const copyPost = () => {
    if (!post || !navigator.clipboard) return;
    navigator.clipboard
      .writeText(post)
      .then(() => setCopied(true))
      .catch(() => {});
  };

  return (
    <section className="w-full max-w-md rounded-xl border border-[var(--border)] bg-[var(--surface-1)] p-4 text-left">
      <div className="mb-2 flex items-center justify-between gap-2">
        <label htmlFor={`post-${job.id}`} className="text-xs font-semibold text-[var(--text-body)]">
          {t("app.done.postText")}
        </label>
        <button
          type="button"
          onClick={copyPost}
          disabled={!post}
          // The tap area reaches 44 px high (::after).
          className={cx(
            "relative inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs font-semibold text-[var(--brand-hover)] after:absolute after:inset-x-0 after:-inset-y-2.5 after:content-[''] hover:bg-[var(--brand-tint)] disabled:opacity-50",
            PRESS,
          )}
          data-testid="done-copy"
        >
          <Icon icon={copied ? Check : Copy} size={13} />
          {copied ? t("app.done.copied") : t("app.done.copyText")}
        </button>
      </div>
      <textarea
        id={`post-${job.id}`}
        value={post}
        onChange={(e) => {
          onText(e.target.value);
          setCopied(false);
          if (postState !== "saving") setPostState("idle");
        }}
        onBlur={savePost}
        rows={4}
        maxLength={5000}
        placeholder={t("app.done.postPlaceholder")}
        aria-describedby={byAi ? `post-${job.id}-ai` : undefined}
        // 16 px on touch screens: iOS zooms into a smaller field.
        className="w-full resize-y rounded-lg border border-[var(--border)] bg-[var(--surface-0)] p-2 text-sm leading-relaxed text-[var(--text-strong)] focus:border-[var(--brand)] focus:outline-none pointer-coarse:text-base"
        data-testid="done-post"
      />
      <div className="mt-1 flex min-h-4 flex-wrap items-baseline justify-between gap-x-3 text-[var(--text-muted)]">
        {byAi && (
          <p id={`post-${job.id}-ai`} className="text-xs" data-testid="done-ai-text">
            {t("app.done.aiText")}
          </p>
        )}
        <div className="text-[11px]" aria-live="polite" data-testid="done-post-state">
          {postState === "saving"
            ? t("app.done.saving")
            : postState === "saved"
              ? t("app.done.saved")
              : postState === "failed"
                ? t("app.done.saveFailed")
                : ""}
        </div>
      </div>
    </section>
  );
}
