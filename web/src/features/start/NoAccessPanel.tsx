"use client";
/**
 * /app/new for an account the closed beta hasn't approved (./useStartGate
 * "none"), in place of the upload card and as large as it: why nothing
 * can be uploaded here, which address is signed in, and the one way on:
 * signing in with the address that is approved. There is no way to ask
 * for access (the owner approves addresses), so none is offered: no form,
 * no button, no mail link. Approved while this shows, the next look at
 * the page opens the card.
 */
import { KeyRound, LogIn } from "lucide-react";
import { useEffect, useState } from "react";
import { PageTitle } from "@/components/PageTitle";
import { Button, PRESS } from "@/components/ui/Button";
import { cx } from "@/components/ui/cx";
import { Icon } from "@/components/ui/Icon";
import { useT } from "@/i18n";
import { refreshMe, useAuthState, useMe } from "@/lib/account";
import { signInHref, signOutTo } from "@/lib/auth";
import s from "./noAccess.module.css";

export function NoAccessPanel() {
  const t = useT();
  const auth = useAuthState();
  const { me } = useMe();
  const [leaving, setLeaving] = useState<"no" | "yes" | "failed">("no");
  const email = auth.email ?? me?.user?.email ?? null;

  // Approved meanwhile (the owner tells people himself): asked again when
  // this shows and when its tab is looked at again.
  useEffect(() => {
    const ask = () => {
      if (document.visibilityState === "visible") void refreshMe();
    };
    ask();
    document.addEventListener("visibilitychange", ask);
    return () => document.removeEventListener("visibilitychange", ask);
  }, []);

  const switchAccount = async () => {
    setLeaving("yes");
    try {
      // (The page goes: to the sign-in page, and from it back here.)
      await signOutTo(signInHref());
    } catch {
      setLeaving("failed");
    }
  };

  return (
    <div className={cx("phase-fade", s.root)} data-testid="start-no-access">
      <PageTitle bar={t("app.start.title")}>{t("app.start.title")}</PageTitle>
      <section className={s.panel} aria-labelledby="no-access-title">
        <div className={s.inner}>
          <span className={s.tile} aria-hidden>
            <Icon icon={KeyRound} size={26} strokeWidth={1.75} />
          </span>
          <h2 id="no-access-title" className={s.title}>
            {t("app.access.title")}
          </h2>
          <p className={s.body}>{t("app.access.body")}</p>
          {email && (
            <div className={s.account} data-testid="no-access-account">
              <span className={s.initial} aria-hidden>
                {email.charAt(0).toUpperCase()}
              </span>
              <div className="min-w-0">
                <p className={s.email} translate="no">
                  {email}
                </p>
                <p className={s.signedIn}>{t("app.access.signedIn")}</p>
              </div>
            </div>
          )}
          <p className={s.question}>{t("app.access.otherEmail")}</p>
          <Button
            variant="tint"
            onClick={() => void switchAccount()}
            disabled={leaving === "yes"}
            data-testid="no-access-switch"
            className={cx(PRESS, s.switch)}
          >
            <Icon icon={LogIn} size={16} />
            {t("app.access.switch")}
          </Button>
          {leaving === "failed" && (
            <p role="alert" className={s.failed}>
              {t("app.errors.connection")}
            </p>
          )}
        </div>
      </section>
    </div>
  );
}
