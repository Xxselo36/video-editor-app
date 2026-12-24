"use client";
/**
 * The one way on for an account the closed beta hasn't approved, on the start
 * page (features/start/NoAccessPanel) and on the account's own: signing in
 * with the address that is approved. There is no way to ask for access (the
 * owner approves addresses), so none is offered: no form, no mail link.
 *
 * While it shows, GET /me is asked again, and the page opens by itself: when
 * somebody looks at its tab again (approved meanwhile: the owner tells people
 * himself), and as long as the server goes by another address than the one
 * that is signed in here. That one was just made the main address, in the
 * profile's window on this very page, and the server asks Clerk for it every
 * half a minute at most (backend/access.py).
 */
import { LogIn } from "lucide-react";
import { useEffect, useState } from "react";
import { Button, PRESS } from "@/components/ui/Button";
import { cx } from "@/components/ui/cx";
import { Icon } from "@/components/ui/Icon";
import { useT } from "@/i18n";
import { refreshMe, useAuthState, useMe } from "@/lib/account";
import { signInHref, signOutTo } from "@/lib/auth";
import s from "./otherAddress.module.css";

const AGAIN_MS = 15_000;
/** Five minutes of it: after that something else is wrong. */
const TIMES = 20;

const ask = () => {
  if (document.visibilityState === "visible") void refreshMe();
};

function useOpensByItself() {
  const { email } = useAuthState();
  const { me } = useMe();
  useEffect(() => {
    ask();
    document.addEventListener("visibilitychange", ask);
    return () => document.removeEventListener("visibilitychange", ask);
  }, []);
  const behind = email !== null && email.toLowerCase() !== me?.user?.email?.toLowerCase();
  useEffect(() => {
    if (!behind) return;
    ask();
    let left = TIMES;
    const id = setInterval(() => (left-- > 0 ? ask() : clearInterval(id)), AGAIN_MS);
    return () => clearInterval(id);
  }, [behind, email]);
}

export function OtherAddress() {
  const t = useT();
  const [leaving, setLeaving] = useState<"no" | "yes" | "failed">("no");
  useOpensByItself();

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
    <>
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
    </>
  );
}
