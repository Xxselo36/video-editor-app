"use client";
/**
 * Einstellungen, at the very top: the way into the dashboard, for the owner
 * alone (GET /me `admin`). Everyone else, and while /me isn't known, has no
 * such row. Its words are the dashboard's (German, else English).
 */
import Link from "next/link";
import { ChevronRight, Gauge } from "lucide-react";
import { Icon } from "@/components/ui/Icon";
import { Label } from "@/features/settings/parts";
import s from "@/features/settings/settings.module.css";
import { useLang } from "@/i18n";
import { isOwner } from "@/lib/access";
import { useMe } from "@/lib/account";
import { ADMIN_PATH, ADMIN_TITLE, OWNER_ROW, dashLang } from "./entry";

export function OwnerRow() {
  const lang = dashLang(useLang());
  const { me } = useMe();
  if (!isOwner(me)) return null;
  return (
    <div className={s.card} lang={lang}>
      <Link href={ADMIN_PATH} className={s.row} data-testid="settings-admin">
        <span className={s.tile} data-tone="brand" aria-hidden="true">
          <Icon icon={Gauge} />
        </span>
        <Label name={ADMIN_TITLE} sub={<span className="normal-nums">{OWNER_ROW[lang]}</span>} />
        <Icon icon={ChevronRight} className={s.chev} />
      </Link>
    </div>
  );
}
