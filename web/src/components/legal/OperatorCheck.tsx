"use client";
/**
 * On the legal pages, for the owner alone: where the imprint and the
 * contracts don't name the same person, address, phone or e-mail
 * (lib/operatorCheck). Nothing while no plans are sold: the server doesn't
 * name its own then.
 */
import { formLang } from "@/features/contract/entry";
import { useLang } from "@/i18n";
import { accessOf } from "@/lib/access";
import { useBillingConfig, useMe } from "@/lib/account";
import { operatorDiffers } from "@/lib/operatorCheck";

const SAY = {
  de: {
    title: "Nur du siehst das: Impressum und Verträge nennen nicht dasselbe.",
    how: "Gleiche beides an: OPERATOR in web/src/lib/legal.ts und CLEO_OPERATOR_… bei Railway.",
    imprint: "Impressum",
    server: "Verträge",
    none: "fehlt",
    name: "Name",
    address: "Anschrift",
    phone: "Telefon",
    email: "E-Mail",
  },
  en: {
    title: "Only you can see this: the imprint and the contracts don't say the same.",
    how: "Make them match: OPERATOR in web/src/lib/legal.ts and CLEO_OPERATOR_… at Railway.",
    imprint: "Imprint",
    server: "Contracts",
    none: "missing",
    name: "Name",
    address: "Address",
    phone: "Phone",
    email: "Email",
  },
} as const;

export function OperatorCheck() {
  const lang = formLang(useLang());
  const server = useBillingConfig()?.operator;
  const { me } = useMe();
  if (!server || accessOf(me) !== "owner") return null;
  const apart = operatorDiffers(server);
  if (!apart.length) return null;
  const say = SAY[lang];
  return (
    <div
      role="note"
      lang={lang}
      data-testid="operator-check"
      className="mb-6 rounded-xl border border-[color-mix(in_srgb,var(--warn)_45%,transparent)] bg-[color-mix(in_srgb,var(--warn)_12%,transparent)] px-4 py-3"
    >
      <p className="font-semibold text-[var(--text-strong)]">{say.title}</p>
      <dl className="mt-2 space-y-2">
        {apart.map(({ field, ...sides }) => (
          <div key={field}>
            <dt className="font-medium text-[var(--text-strong)]">{say[field]}</dt>
            <dd className="wrap-break-word">
              {say.imprint}: {sides.imprint || say.none}
            </dd>
            <dd className="wrap-break-word">
              {say.server}: {sides.server}
            </dd>
          </div>
        ))}
      </dl>
      <p className="mt-2 wrap-break-word">{say.how}</p>
    </div>
  );
}
