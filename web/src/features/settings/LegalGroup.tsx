"use client";
/**
 * Einstellungen, "Rechtliches": what the legal footer of the other screens
 * holds (it stays away here, app/globals.css), so the ways out of a contract
 * too, by the same rule (lib/selling/waysOut). "Vertrag widerrufen" is a
 * button of its own below the rows while something can be withdrawn, after
 * that one more row.
 */
import Link from "next/link";
import { CalendarX2, ChevronRight, FileText, Undo2, type LucideIcon } from "lucide-react";
import { WithdrawButton } from "@/components/site/ContractLinks";
import { Icon } from "@/components/ui/Icon";
import { WAYS_OUT } from "@/features/contract/entry";
import { useT } from "@/i18n";
import { useDeEn } from "@/lib/i18n/deEn";
import { CANCEL_PATH, WITHDRAW_PATH } from "@/lib/paths";
import { useWaysOut } from "@/lib/selling/waysOut";
import { Label } from "./parts";
import s from "./settings.module.css";

const PAGES = [
  ["/imprint", "site.footer.imprint"],
  ["/privacy", "site.footer.privacy"],
  ["/terms", "site.footer.terms"],
] as const;

function LegalRow({ href, icon, name, lang }: { href: string; icon: LucideIcon; name: string; lang?: string }) {
  return (
    <Link href={href} className={s.row} lang={lang}>
      <span className={s.tile} aria-hidden="true">
        <Icon icon={icon} />
      </span>
      <Label name={name} />
      <Icon icon={ChevronRight} className={s.chev} />
    </Link>
  );
}

export function LegalGroup() {
  const t = useT();
  const lang = useDeEn();
  const ways = useWaysOut();
  return (
    <section className={s.group} aria-labelledby="settings-legal-h" data-testid="settings-legal" data-legal-links="">
      <h2 id="settings-legal-h" className={s.groupTitle}>
        {t("app.settings.legal")}
      </h2>
      <div className={s.card}>
        {PAGES.map(([href, key]) => (
          <LegalRow key={href} href={href} icon={FileText} name={t(key)} />
        ))}
        {ways.cancel && <LegalRow href={CANCEL_PATH} icon={CalendarX2} name={WAYS_OUT[lang].cancel} lang={lang} />}
        {ways.withdraw === "link" && (
          <LegalRow href={WITHDRAW_PATH} icon={Undo2} name={WAYS_OUT[lang].withdraw} lang={lang} />
        )}
      </div>
      {ways.withdraw === "button" && <WithdrawButton size="row" />}
    </section>
  );
}
