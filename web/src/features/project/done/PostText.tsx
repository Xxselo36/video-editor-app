"use client";
/**
 * Step 2 after an export: the post text, the AI's caption and hashtags,
 * whole (the field grows with it) and editable (saved on blur), and the
 * button that copies it as the field holds it. No regenerate (G7). The
 * text is the caller's (`text`, `onText`: a new export starts it over).
 * While it is the AI's, unedited, a quiet label under the field says so
 * (EU AI Act, Art. 50): never part of what is copied, and gone once the
 * words are the user's.
 */
import { Check, Copy } from "lucide-react";
import { useLayoutEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/Button";
import { Icon } from "@/components/ui/Icon";
import { useT } from "@/i18n";
import type { JobStatus } from "@/features/jobs/types";
import { saveSocialCaption } from "../projectApi";
import ps from "../preview.module.css";
import s from "./steps.module.css";

/** The AI's caption and its hashtags ("" without any). */
function aiPostText(job: JobStatus): string {
  const tags = (job.social_hashtags ?? []).map((h) => `#${h.replace(/^#/, "")}`).join(" ");
  return [job.social_caption ?? "", tags].filter(Boolean).join("\n\n");
}

/** The text the field starts with: the user's edit, else the AI's. */
export function initialPostText(job: JobStatus): string {
  return job.social_caption_edited ?? aiPostText(job);
}

export function PostText({
  job,
  text: post,
  onText,
  copied,
  onCopied,
  next,
}: {
  job: JobStatus;
  text: string;
  onText: (text: string) => void;
  /** This very text was copied last. */
  copied: boolean;
  onCopied: (text: string) => void;
  /** Copying is the step that is next: the violet button. */
  next: boolean;
}) {
  const t = useT();
  const savedPost = useRef(post);
  const [postState, setPostState] = useState<"idle" | "saving" | "saved" | "failed">("idle");
  const byAi = post !== "" && post === aiPostText(job);
  // As tall as its text, also where the browser knows no field-sizing (Safari before 26).
  const field = useRef<HTMLTextAreaElement>(null);
  useLayoutEffect(() => {
    const el = field.current;
    if (!el || CSS.supports("field-sizing", "content")) return;
    const fit = () => {
      el.style.height = "auto";
      el.style.height = `${el.scrollHeight + 2}px`;
    };
    fit();
    window.addEventListener("resize", fit);
    return () => window.removeEventListener("resize", fit);
  }, [post]);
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
    if (!post.trim() || !navigator.clipboard) return;
    navigator.clipboard
      .writeText(post)
      .then(() => onCopied(post))
      .catch(() => {});
  };

  return (
    <>
      <textarea
        ref={field}
        id={`post-${job.id}`}
        value={post}
        onChange={(e) => {
          onText(e.target.value);
          if (postState !== "saving") setPostState("idle");
        }}
        onBlur={savePost}
        rows={3}
        maxLength={5000}
        placeholder={t("app.done.postPlaceholder")}
        aria-label={t("app.done.postText")}
        aria-describedby={byAi ? `post-${job.id}-ai` : undefined}
        className={s.text}
        data-testid="done-post"
      />
      <div className={s.under}>
        {byAi && (
          <p id={`post-${job.id}-ai`} data-testid="done-ai-text">
            {t("app.done.aiText")}
          </p>
        )}
        <div aria-live="polite" data-testid="done-post-state">
          {postState === "saving"
            ? t("app.done.saving")
            : postState === "saved"
              ? t("app.done.saved")
              : postState === "failed"
                ? t("app.done.saveFailed")
                : ""}
        </div>
      </div>
      {post.trim() && (
        <Button size="lg" variant={next ? "primary" : "tint"} className={ps.act} onClick={copyPost} data-testid="done-copy-post" data-copied={copied || undefined}>
          <Icon icon={copied ? Check : Copy} size={18} />
          {t(copied ? "app.done.copied" : "app.done.copyPostText")}
        </Button>
      )}
    </>
  );
}
