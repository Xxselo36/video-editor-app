"use client";
/**
 * A phone's "Text kopieren" under Teilen (owner, Dec 2026: phones keep
 * the big Teilen plus "Text kopieren" for the post text): copies the post
 * text as the field holds it, then says "Kopiert" until the text changes.
 * Nothing when there is no text. The field's own Kopieren stays.
 */
import { Check, Copy } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/Button";
import { Icon } from "@/components/ui/Icon";
import { useT } from "@/i18n";

export function CopyPostButton({ text, className }: { text: string; className?: string }) {
  const t = useT();
  // The text copied last: "Kopiert" while the field still holds it.
  const [copiedText, setCopiedText] = useState<string | null>(null);
  if (!text.trim()) return null;
  const copied = copiedText === text;
  const copy = () => {
    if (!navigator.clipboard) return;
    navigator.clipboard
      .writeText(text)
      .then(() => setCopiedText(text))
      .catch(() => {});
  };
  return (
    <Button size="lg" variant="tint" className={className} onClick={copy} data-testid="done-copy-post" data-copied={copied || undefined}>
      <Icon icon={copied ? Check : Copy} size={18} />
      {t(copied ? "app.done.copied" : "app.done.copyPostText")}
    </Button>
  );
}
