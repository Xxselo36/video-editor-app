"use client";
/**
 * The Vorschau's shape while its job can't be loaded because the server
 * can't be reached (offline, a restart or an outage: jobPoll keeps trying
 * by itself, backing off to 30 s): after UNREACHABLE_AFTER failed tries
 * in a row it says so where the buttons will be, with "Erneut versuchen"
 * (asks at once). Until then, and once the job comes, nothing changes:
 * loading looks like loading. Its line is a live region from the start,
 * so screen readers hear it when it fills.
 */
import { CloudOff } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/Button";
import { cx } from "@/components/ui/cx";
import { Icon } from "@/components/ui/Icon";
import { useT } from "@/i18n";
import { UNREACHABLE_AFTER } from "./jobPoll";
import { ButtonSkeletons } from "./PreviewSkeleton";
import s from "./preview.module.css";

export function Unreachable({ failures, onRetry }: { failures: number; onRetry: () => void }) {
  const t = useT();
  // A try asked for here is out until its answer: another failure (the
  // count grows) or the job, which replaces this shape.
  const [askedAt, setAskedAt] = useState<number | null>(null);
  const unreachable = failures >= UNREACHABLE_AFTER;
  const trying = askedAt === failures;
  return (
    <>
      <div role="status" className={s.status} data-testid="project-offline">
        {unreachable && (
          <p className={cx(s.notice, "phase-fade")} data-tone="warn">
            <Icon icon={CloudOff} size={16} />
            <span>{t("app.preview.offline")}</span>
          </p>
        )}
      </div>
      {unreachable ? (
        <Button
          size="lg"
          variant="tint"
          className={cx(s.act, trying && s.working)}
          aria-disabled={trying || undefined}
          onClick={
            trying
              ? undefined
              : () => {
                  setAskedAt(failures);
                  onRetry();
                }
          }
          data-testid="project-offline-retry"
        >
          {t("app.errors.tryAgain")}
        </Button>
      ) : (
        <ButtonSkeletons />
      )}
    </>
  );
}
