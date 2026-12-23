"use client";
/**
 * /app/new for an account the closed beta hasn't approved (./useStartGate
 * "none"), in place of the upload card and as large as it: why nothing
 * can be uploaded here, which address is signed in, and the one way on
 * (components/auth/OtherAddress). Approved while this shows, the next look
 * at the page opens the card.
 */
import { KeyRound } from "lucide-react";
import { OtherAddress } from "@/components/auth/OtherAddress";
import { PageTitle } from "@/components/PageTitle";
import { cx } from "@/components/ui/cx";
import { Icon } from "@/components/ui/Icon";
import { useT } from "@/i18n";
import { useAuthState, useMe } from "@/lib/account";
import s from "./noAccess.module.css";

export function NoAccessPanel() {
  const t = useT();
  const auth = useAuthState();
  const { me } = useMe();
  const email = auth.email ?? me?.user?.email ?? null;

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
          <OtherAddress />
        </div>
      </section>
    </div>
  );
}
