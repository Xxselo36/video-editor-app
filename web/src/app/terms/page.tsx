import { pageMetadata } from "@/lib/seo";
import Link from "next/link";
import { H, LegalPage, LegalTitle, Mail, Ul } from "@/components/legal/LegalPage";
import { BETA_GRANT, OPERATOR, STORAGE_DAYS, VIDEO_RULES } from "@/lib/legal";
import { AUTH_ENABLED, BILLING_COPY, CLOSED_BETA } from "@/lib/auth";

export const generateMetadata = pageMetadata({
  path: "/terms",
  title: "Terms – Nutzungsbedingungen",
  description: "Terms of service of CleoCuts (beta): your content and our rights to process it, prohibited content and how to report illegal content.",
});

/*
 * Beta terms. TODO(owner/lawyer): review before selling plans (consumer
 * law, the right of withdrawal for digital services, liability, minimum
 * age).
 *
 * DRAFT — the paid-plan sections (§§ 8–10, shown only with
 * NEXT_PUBLIC_BILLING_ENABLED) are drafts that a lawyer must review
 * before paid plans go live. Subscriptions are sold through Stripe
 * Managed Payments: Sold through Link, LLC (Link, a Stripe company) is
 * merchant of record and charges, and in the countries Stripe covers for
 * tax (docs.stripe.com/payments/managed-payments/tax-compliance) remits
 * VAT and invoices in its own name, as our undisclosed agent (Stripe
 * Managed Payments Terms §§ 2.1(a), 4(e)); elsewhere the invoice is in
 * our name and the tax is ours; it is "not the seller of record", so never call Link the seller
 * here. We stay responsible for the product and for consumer law. Keep
 * the text consistent with Link's "Sold Through Link Terms"
 * (link.com/terms#sold-through-link-terms).
 *
 * Follow-up before go-live: our own cancellation button (§ 312k BGB,
 * "Verträge hier kündigen") and withdrawal function (§ 356a BGB,
 * "Vertrag widerrufen"). Once they exist, update §§ 9 and 10 to name
 * them; until then these sections name only the routes that exist today
 * ("Abo verwalten" = Stripe customer portal, the Link account, e-mail
 * and Link support).
 *
 * Also before go-live: the express request to start before the withdrawal
 * period ends (§ 357a Abs. 2 BGB) plus the Art. 246a EGBGB withdrawal
 * information, collected before checkout on /pricing and stored with a
 * timestamp against the user (Managed Payments Checkout carries no
 * consent text); only then cite § 357a(2) in § 10 (Wertersatz for the
 * part already provided), and only for purchases with that record —
 * lawyer to confirm. Until then § 10 promises no Wertersatz: without that
 * record the full fee is refunded on withdrawal.
 *
 * No voluntary money-back guarantee (owner decision 5): never promise
 * one here.
 */

/** External link in the legal text (Link's buyer terms, link.com). */
function Ext({ href, children }: { href: string; children: React.ReactNode }) {
  return (
    <a href={href} className="underline underline-offset-2">
      {children}
    </a>
  );
}

const LINK_TERMS = "https://link.com/terms#sold-through-link-terms";

// Build-time switches, as on the privacy page: the terms describe only
// what is switched on — accounts (§ 3, the reasons in § 6), the closed beta
// (accounts without paid plans: §§ 1, 8 and 9) and paid plans (§§ 8–10).
// Without paid plans there is no withdrawal section, so the sections after
// § 9 move up one.
// § 7 is the storage rule being on (CLEO_STORAGE_RULE=on, the same for every
// plan and with accounts off), § 8 with accounts on (the closed beta's and
// the paid plans') names what the server refuses at its defaults (lib/legal
// STORAGE_DAYS, VIDEO_RULES).
const PLANS_LIVE = BILLING_COPY;
const AFTER_PLANS = PLANS_LIVE ? 11 : 10;

/** How often a video can be exported: the same for the closed beta and for
 *  every plan. */
const EXPORTS_RULE = {
  de: (
    <li>
      Jedes Video kannst du {VIDEO_RULES.exports}-mal exportieren. Fehlgeschlagene und abgebrochene Exporte zählen
      nicht. Danach kannst du das fertige Video weiter herunterladen, bis es gelöscht wird (Abschnitt 7). Für eine
      neue Version lädst du das Video noch einmal hoch; seine Länge zählt dann erneut.
    </li>
  ),
  en: (
    <li>
      You can export each video {VIDEO_RULES.exports}&nbsp;times. Failed and cancelled exports don&apos;t count.
      After that you can still download the finished video until it is deleted (section 7). For a new version you
      upload the video again; its length then counts again.
    </li>
  ),
};

const German = (
  <>
    <LegalTitle lang="de" title="Nutzungsbedingungen" subtitle="Beta-Fassung" doc="terms" />

    <H>1. Geltungsbereich</H>
    <p>
      Diese Bedingungen gelten für die Nutzung von CleoCuts (cleocuts.com), betrieben von {OPERATOR.name} (Angaben
      im <Link href="/imprint" className="underline underline-offset-2">Impressum</Link>). Abweichende Bedingungen
      von Nutzern gelten nicht.{" "}
      {CLOSED_BETA
        ? "CleoCuts befindet sich in einer geschlossenen Beta: Videos hochladen und exportieren können nur Konten, deren E-Mail-Adresse wir freigeschaltet haben. Einen Anspruch auf eine Freischaltung gibt es nicht."
        : "CleoCuts befindet sich in einer offenen Beta."}{" "}
      Der Vertrag über die Nutzung kommt
      zustande, wenn du ein Video hochlädst; der Upload-Bildschirm weist dabei auf diese Bedingungen hin.
    </p>

    <H>2. Der Dienst</H>
    <p>
      CleoCuts bearbeitet Videos, die du hochlädst: Es erkennt die Sprache, entfernt Pausen, Füllwörter und
      verpatzte Takes, fügt Untertitel hinzu und rendert das Ergebnis. Die Ergebnisse entstehen automatisch mit
      KI und können Fehler enthalten — bitte prüfe sie vor dem Veröffentlichen. Während der Beta können sich
      Funktionen ändern und der Dienst kann zeitweise nicht verfügbar sein; einen Anspruch auf eine bestimmte
      Verfügbarkeit gibt es nicht.
    </p>

    <H>3. Mindestalter und Konto</H>
    <p>
      Du musst mindestens 16 Jahre alt sein; mit dem Hochladen bestätigst du das.{" "}
      {AUTH_ENABLED
        ? "Wenn du ein Konto anlegst, halte deine Zugangsdaten geheim; du bist für die Nutzung unter deinem Konto verantwortlich. Ein Konto ist persönlich und darf nicht geteilt werden. Du kannst es jederzeit löschen."
        : "Ein Konto brauchst du nicht."}
    </p>

    <H>4. Deine Inhalte und unser Recht, sie zu verarbeiten</H>
    <p>
      Alle Rechte an deinen Videos bleiben bei dir. Du räumst uns das einfache, auf die Dauer der Speicherung
      beschränkte Recht ein, deine Inhalte zu speichern, zu vervielfältigen, zu bearbeiten (schneiden,
      transkribieren, untertiteln, umwandeln) und dir bereitzustellen — ausschließlich, um den Dienst für dich zu
      erbringen, auch durch unsere Dienstleister (siehe{" "}
      <Link href="/privacy" className="underline underline-offset-2">Datenschutzerklärung</Link>). Wir
      veröffentlichen deine Inhalte nicht und nutzen sie nicht zu Werbezwecken.
    </p>

    <H>5. Deine Zusicherungen</H>
    <p>
      Du lädst nur Inhalte hoch, an denen du die nötigen Rechte hast. Insbesondere sicherst du zu, dass alle
      Personen, die in deinen Videos zu sehen oder zu hören sind (Gesicht, Stimme), mit der Aufnahme und ihrer
      Bearbeitung einverstanden sind, und dass du die Rechte an verwendeter Musik und an sonstigem Material
      Dritter besitzt. Verletzt du diese Zusicherungen schuldhaft, stellst du uns von daraus folgenden Ansprüchen
      Dritter frei.
    </p>

    <H>6. Verbotene Inhalte und Nutzung</H>
    <p className="mb-2">Nicht erlaubt sind insbesondere Inhalte, die</p>
    <Ul>
      <li>gegen geltendes Recht verstoßen oder Rechte Dritter verletzen (etwa Urheber-, Marken- oder Persönlichkeitsrechte);</li>
      <li>sexuelle Darstellungen von Minderjährigen, nicht einvernehmliche intime Aufnahmen oder pornografische Inhalte enthalten;</li>
      <li>Gewalt verherrlichen, zu Hass oder Gewalt aufrufen oder Menschen wegen geschützter Merkmale herabwürdigen;</li>
      <li>Terrorismus unterstützen oder verfassungswidrige Kennzeichen verbreiten;</li>
      <li>andere belästigen, bedrohen oder private Daten Dritter offenlegen;</li>
      <li>echte Personen ohne deren Einwilligung täuschend echt nachahmen (Deepfakes).</li>
    </Ul>
    <p className="mt-2">
      Ebenso verboten ist es, den Dienst zu stören oder zu überlasten, Limits zu umgehen, Schadsoftware
      hochzuladen oder den Dienst ohne unsere Erlaubnis automatisiert zu nutzen.
    </p>
    <p className="mt-2">
      Wir durchsuchen hochgeladene Inhalte nicht automatisch nach Verstößen. Rechtswidrige Inhalte kann uns jeder
      per E-Mail melden (siehe{" "}
      <Link href="/imprint#melden" className="underline underline-offset-2">
        Impressum, „Rechtswidrige Inhalte melden“
      </Link>
      ); jede Meldung prüft ein Mensch. Verstößt ein Inhalt gegen geltendes Recht oder gegen diese Bedingungen,
      können wir das Projekt löschen und weitere Uploads sperren.
    </p>
    <p className="mt-2">
      {/* No-break spaces: the closing dash stays with its word and the
          article with its number and law, so a phone line never starts
          with "–," or "DSA)." */}
      Bist du mit unserer Entscheidung nicht einverstanden – ob du gemeldet hast oder betroffen bist&nbsp;–, schreib
      uns an <Mail address={OPERATOR.email} />; wir prüfen sie dann erneut. Der Weg zu den Gerichten bleibt dir
      offen.{" "}
      {AUTH_ENABLED
        ? "Löschen oder sperren wir deine Inhalte, nennen wir dir die Gründe per E-Mail (Art.\u00a017\u00a0DSA)."
        : "Solange CleoCuts ohne Konto genutzt wird, kennen wir keine Kontaktdaten der Uploader; sobald es Konten mit E-Mail-Adresse gibt, nennen wir den Betroffenen bei jeder solchen Entscheidung die Gründe per E-Mail (Art.\u00a017\u00a0DSA)."}
    </p>

    <H>7. Speichern und Löschen</H>
    <Ul>
      <li>
        Jedes Projekt zeigt dir, bis wann du es bearbeiten kannst. Hast du es exportiert, steht dort auch, wie lange
        das fertige Video bleibt. Es gilt der Tag, der dort steht; bei älteren Projekten kann er später liegen als
        hier beschrieben.
      </li>
      <li>
        <b>Projekt:</b> Deine Aufnahme und das Projekt löschen wir {STORAGE_DAYS.edit}&nbsp;Tage nach dem Hochladen.
        Danach kannst du es nicht mehr bearbeiten oder exportieren.
      </li>
      <li>
        <b>Fertiges Video:</b> Das löschen wir {STORAGE_DAYS.keep}&nbsp;Tage nach dem letzten Export, zusammen mit
        Titel, Text für deinen Post und Untertitel-Dateien.
      </li>
      <li>Hast du ein Projekt nie exportiert, ist nach den {STORAGE_DAYS.edit}&nbsp;Tagen alles weg.</li>
      <li>
        Wir löschen erst, wenn der angezeigte Tag vorbei ist. Gelöschtes können wir nicht wiederherstellen. Lade
        fertige Videos deshalb rechtzeitig herunter.
      </li>
    </Ul>

    {PLANS_LIVE ? (
      <>
        <H>8. Tarife und Zahlung</H>
        <Ul>
          <li>
            {/* Explicit space: the compiler drops it before a multi-line
                text with an entity in it ("LLC(Link"). */}
            Bezahlte Tarife sind Monatsabos. Kauf und Zahlung laufen über Stripe Managed Payments: Den Kauf
            wickelt <b>Sold through Link, LLC</b>{" "}
            (Link, ein Unternehmen von Stripe, USA) als „Merchant of
            Record“ in eigenem Namen ab („Sold through Link“). Link bucht den Betrag ab und führt in den von
            Stripe abgedeckten Ländern (u.&nbsp;a. EU, Vereinigtes Königreich, Schweiz, USA) die Umsatzsteuer ab
            und stellt dort die Rechnungen in eigenem Namen aus. In anderen Ländern stellen wir die Rechnung in
            unserem Namen aus und sind für die Steuer verantwortlich. Auf deinem Kontoauszug beginnt die
            Abbuchung mit „LINK.COM*“. Für den Kauf gelten zusätzlich die{" "}
            <Ext href={LINK_TERMS}>Käuferbedingungen von Link („Sold Through Link Terms“)</Ext>. Für CleoCuts
            selbst – die Leistung, die du kaufst – sind wir verantwortlich.
          </li>
          <li>
            Jeder Tarif enthält Videominuten pro Abrechnungsmonat, gezählt nach der Länge der hochgeladenen Videos,
            mindestens {VIDEO_RULES.minMinutes}&nbsp;Minute pro Video; Bearbeiten und Exportieren kosten keine Minuten.
            Nicht genutzte Minuten verfallen am Ende des Monats. Ein Video, das länger ist als deine restlichen
            Minuten, kann erst im nächsten Zeitraum oder nach einem Upgrade hochgeladen werden.
          </li>
          {EXPORTS_RULE.de}
          <li>
            Scheitert die Verarbeitung aus einem technischen Grund auf unserer Seite, oder enthält ein Video keine
            oder kaum Sprache (weniger als 10 Sekunden), werden die Minuten automatisch gutgeschrieben.
          </li>
          <li>Preise enthalten die gesetzliche Umsatzsteuer, soweit sie anfällt.</li>
        </Ul>

        <H>9. Kündigung</H>
        <p>
          Du kannst dein Abo jederzeit kündigen: in deinem Konto über „Abo verwalten“ (das Kundenportal von
          Stripe) oder in deinem Link-Konto auf link.com. Die Kündigung wird zum Ende des bezahlten Abrechnungszeitraums wirksam; bis dahin kannst du CleoCuts
          weiter nutzen. Die Nutzung ohne Abo kannst du jederzeit beenden und deine Projekte löschen. Wir können
          die Nutzung mit einer Frist von 30&nbsp;Tagen beenden, bei schweren Verstößen gegen die Abschnitte 5 oder 6
          auch fristlos.
        </p>

        <H>10. Widerrufsrecht und Erstattungen</H>
        <p>
          Eine freiwillige Geld-zurück-Garantie bieten wir nicht an. Als Verbraucher hast du ein gesetzliches
          Widerrufsrecht von 14&nbsp;Tagen ab Vertragsschluss. Den Widerruf kannst du innerhalb der Frist per
          E-Mail an <Mail address={OPERATOR.email} />{" "}
          erklären oder beim Link-Support (support.link.com): Stelle dort eine Erstattungsanfrage und gib als Grund „cooling off period“ an. Erstattet wird auf das
          Zahlungsmittel, mit dem du bezahlt hast.
        </p>
      </>
    ) : CLOSED_BETA ? (
      <>
        <H>8. Kosten und Beta-Minuten</H>
        <Ul>
          <li>
            In der geschlossenen Beta zahlst du nichts. Bezahlte Tarife gibt es noch nicht; bevor du einen kaufen
            kannst, veröffentlichen wir dafür eigene Bedingungen.
          </li>
          <li>
            Eine freigeschaltete E-Mail-Adresse bekommt {BETA_GRANT.months}&nbsp;Monate lang jeden Monat{" "}
            {BETA_GRANT.minutes}&nbsp;Minuten, gerechnet ab der ersten Anmeldung mit dieser Adresse. Gezählt wird die
            Länge der hochgeladenen Videos, mindestens {VIDEO_RULES.minMinutes}&nbsp;Minute pro Video; Bearbeiten und
            Exportieren kosten keine Minuten. Nicht genutzte Minuten verfallen am Ende des Monats.
          </li>
          {EXPORTS_RULE.de}
          <li>
            Scheitert die Verarbeitung aus einem technischen Grund auf unserer Seite, oder enthält ein Video keine
            oder kaum Sprache (weniger als 10 Sekunden), werden die Minuten automatisch gutgeschrieben.
          </li>
          <li>
            Braucht die Verarbeitung für ein Konto ungewöhnlich viel Rechenleistung, können neue Uploads und Exporte
            für einige Zeit pausieren. CleoCuts sagt dir dann, ab wann sie wieder gehen.
          </li>
        </Ul>

        <H>9. Ende der Nutzung</H>
        <p>
          Du kannst die Nutzung jederzeit beenden und deine Projekte löschen. Wir können eine Freischaltung jederzeit
          zurücknehmen. Neue Uploads und Exporte gehen dann nicht mehr; deine Projekte kannst du weiter ansehen und
          bearbeiten und fertige Videos herunterladen, bis sie gelöscht werden (Abschnitt 7). Die Nutzung insgesamt
          können wir mit einer Frist von 30&nbsp;Tagen beenden, bei schweren Verstößen gegen die Abschnitte 5 oder 6
          auch fristlos.
        </p>
      </>
    ) : (
      <>
        <H>8. Kosten</H>
        <p>
          Während der offenen Beta ist CleoCuts kostenlos. Bezahlte Tarife gibt es noch nicht; bevor du einen
          kaufen kannst, veröffentlichen wir dafür eigene Bedingungen.
        </p>

        <H>9. Ende der Nutzung</H>
        <p>
          Du kannst die Nutzung jederzeit beenden und deine Projekte löschen. Wir können die Nutzung mit einer
          Frist von 30&nbsp;Tagen beenden, bei schweren Verstößen gegen die Abschnitte 5 oder 6 auch fristlos.
        </p>
      </>
    )}

    <H>{AFTER_PLANS}. Haftung</H>
    <p>
      Wir haften unbeschränkt für Vorsatz und grobe Fahrlässigkeit sowie für Schäden aus der Verletzung von
      Leben, Körper oder Gesundheit. Bei leichter Fahrlässigkeit haften wir nur für die Verletzung wesentlicher
      Vertragspflichten und begrenzt auf den typischen, vorhersehbaren Schaden. Die Haftung nach dem
      Produkthaftungsgesetz bleibt unberührt.
    </p>

    <H>{AFTER_PLANS + 1}. Änderungen</H>
    <p>
      {PLANS_LIVE
        ? "Wir können diese Bedingungen mit angemessener Ankündigung ändern (etwa per E-Mail). Bist du nicht einverstanden, kannst du vor Wirksamwerden der Änderung kündigen."
        : "Ändern wir diese Bedingungen, kündigen wir das auf der Website an. Die neue Fassung gilt für Uploads nach der Änderung."}
    </p>

    <H>{AFTER_PLANS + 2}. Schlussbestimmungen</H>
    <p>
      Es gilt deutsches Recht unter Ausschluss des UN-Kaufrechts; zwingende Verbraucherschutzvorschriften des
      Staates, in dem du lebst, bleiben unberührt. Kontakt: <Mail address={OPERATOR.email} />
    </p>
  </>
);

const English = (
  <>
    <LegalTitle lang="en" title="Terms of service" subtitle="Beta version" doc="terms" />

    <H>1. Scope</H>
    <p>
      These terms apply to the use of CleoCuts (cleocuts.com), operated by {OPERATOR.name} (details in the{" "}
      <Link href="/imprint" className="underline underline-offset-2">imprint</Link>). Different terms of users do
      not apply.{" "}
      {CLOSED_BETA
        ? "CleoCuts is in a closed beta: only accounts whose e-mail address we have approved can upload and export videos. There is no claim to approval."
        : "CleoCuts is in an open beta."}{" "}
      The contract for using CleoCuts is concluded when you upload a
      video; the upload screen points you to these terms when you do.
    </p>

    <H>2. The service</H>
    <p>
      CleoCuts edits videos you upload: it recognises the speech, removes pauses, filler words and failed takes,
      adds captions and renders the result. Results are produced automatically with AI and may contain mistakes
      — please check them before publishing. During the beta, features may change and the service may be
      unavailable at times; there is no claim to a particular availability.
    </p>

    <H>3. Minimum age and account</H>
    <p>
      You must be at least 16 years old; by uploading, you confirm that you are.{" "}
      {AUTH_ENABLED
        ? "If you create an account, keep your sign-in details confidential; you are responsible for activity under your account. An account is personal and may not be shared. You can delete it at any time."
        : "You don't need an account."}
    </p>

    <H>4. Your content and our right to process it</H>
    <p>
      You keep all rights to your videos. You grant us the simple (non-exclusive) right, limited to the time we
      store them, to store, copy, edit (cut, transcribe, caption, convert) and provide your content to you — only
      to provide the service to you, including through our service providers (see the{" "}
      <Link href="/privacy" className="underline underline-offset-2">privacy policy</Link>). We do not publish
      your content and do not use it for advertising.
    </p>

    <H>5. Your assurances</H>
    <p>
      You only upload content you have the necessary rights to. In particular, you assure that every person who
      can be seen or heard in your videos (face, voice) has agreed to the recording and to its editing, and that
      you hold the rights to any music and other third-party material you use. If you culpably breach these
      assurances, you indemnify us against the resulting claims of third parties.
    </p>

    <H>6. Prohibited content and use</H>
    <p className="mb-2">In particular, content is not allowed that</p>
    <Ul>
      <li>breaks the law or infringes the rights of others (such as copyright, trademarks or personality rights);</li>
      <li>contains sexual depictions of minors, non-consensual intimate imagery or pornographic content;</li>
      <li>glorifies violence, incites hatred or violence, or degrades people for protected characteristics;</li>
      <li>supports terrorism or spreads unconstitutional symbols;</li>
      <li>harasses or threatens others or discloses private data of third parties;</li>
      <li>deceptively imitates real people without their consent (deepfakes).</li>
    </Ul>
    <p className="mt-2">
      It is also prohibited to disrupt or overload the service, circumvent limits, upload malware or use the
      service in an automated way without our permission.
    </p>
    <p className="mt-2">
      We do not scan uploaded content automatically for violations. Anyone can notify us of illegal content by
      e-mail (see the{" "}
      <Link href="/imprint#report" className="underline underline-offset-2">
        imprint, “Report illegal content”
      </Link>
      ); a person reviews every notice. If content breaks the law or these terms, we may delete the project and
      block further uploads.
    </p>
    <p className="mt-2">
      If you disagree with our decision — whether you sent the notice or are affected by it&nbsp;— write to{" "}
      <Mail address={OPERATOR.email} />; we will then review it again. You can also go to court.{" "}
      {AUTH_ENABLED
        ? "If we delete or block your content, we send you the reasons by e-mail (Art.\u00a017\u00a0DSA)."
        : "As long as CleoCuts is used without an account, we know no contact details of uploaders; once there are accounts with an e-mail address, we will send those affected the reasons for every such decision by e-mail (Art.\u00a017\u00a0DSA)."}
    </p>

    <H>7. Storage and deletion</H>
    <Ul>
      <li>
        Every project shows you until when you can edit it. Once you have exported it, it also says how long the
        finished video stays. The day shown there counts; for older projects it can be later than described here.
      </li>
      <li>
        <b>Project:</b> We delete your recording and the project {STORAGE_DAYS.edit}&nbsp;days after the upload. After
        that you can no longer edit or export it.
      </li>
      <li>
        <b>Finished video:</b> We delete it {STORAGE_DAYS.keep}&nbsp;days after the last export, together with its
        title, the text for your post and the caption files.
      </li>
      <li>If you never exported a project, everything is gone after the {STORAGE_DAYS.edit}&nbsp;days.</li>
      <li>
        We only delete once the day shown is over. We can&apos;t restore what has been deleted, so download finished
        videos in time.
      </li>
    </Ul>

    {PLANS_LIVE ? (
      <>
        <H>8. Plans and payment</H>
        <Ul>
          <li>
            {/* Explicit spaces: the compiler drops them before a multi-line
                text with an entity in it ("LLC(Link"). */}
            Paid plans are monthly subscriptions. Purchase and payment run through Stripe Managed Payments:{" "}
            <b>Sold through Link, LLC</b>{" "}
            (Link, a Stripe company, USA) handles the purchase in its own name as Merchant of Record (“Sold
            through Link”). Link charges you and, in the countries Stripe covers for tax (including the EU, UK,
            Switzerland and the US), remits VAT and issues your invoices in its own name. Elsewhere the invoice is
            issued in our name and we handle the tax. The charge on your statement starts with “LINK.COM*”. Link&apos;s{" "}
            <Ext href={LINK_TERMS}>buyer terms (“Sold Through Link Terms”)</Ext>{" "}
            also apply to the purchase. We are responsible for CleoCuts itself – the service you buy.
          </li>
          <li>
            Each plan includes minutes of video per billing month, counted by the length of the videos you upload,
            at least {VIDEO_RULES.minMinutes}&nbsp;minute per video; editing and exporting cost no minutes. Unused minutes expire at the end of the month. A video longer than your remaining minutes can only be
            uploaded in the next period or after an upgrade.
          </li>
          {EXPORTS_RULE.en}
          <li>
            If processing fails for a technical reason on our side, or a video contains no or hardly any speech
            (less than 10 seconds), the minutes are credited back automatically.
          </li>
          <li>Prices include statutory VAT where applicable.</li>
        </Ul>

        <H>9. Cancellation</H>
        <p>
          You can cancel your subscription at any time: in your account under “Manage subscription” (Stripe&apos;s
          customer portal) or in your Link account at link.com. The cancellation takes effect at the end of the paid billing period; until then you can keep
          using CleoCuts. Without a subscription you can stop using the service and delete your projects at any
          time. We may end your use with 30&nbsp;days&apos; notice, or without notice for serious violations of
          sections 5 or 6.
        </p>

        <H>10. Right of withdrawal and refunds</H>
        <p>
          We do not offer a voluntary money-back guarantee. As a consumer you have a statutory right of withdrawal
          of 14&nbsp;days from the conclusion of the contract. You can declare your withdrawal within that period by
          e-mail to <Mail address={OPERATOR.email} />{" "}
          or to Link support (support.link.com): open a refund request there and give “cooling off period” as the reason. The refund goes to the payment method you paid with.
        </p>
      </>
    ) : CLOSED_BETA ? (
      <>
        <H>8. Price and beta minutes</H>
        <Ul>
          <li>
            You pay nothing in the closed beta. There are no paid plans yet; before you can buy one, we will publish
            separate terms for it.
          </li>
          <li>
            An approved e-mail address gets {BETA_GRANT.minutes}&nbsp;minutes every month for {BETA_GRANT.months}
            &nbsp;months, counted from the first sign-in with that address. What counts is the length of the videos
            you upload, at least {VIDEO_RULES.minMinutes}&nbsp;minute per video; editing and exporting cost no minutes.
            Unused minutes expire at the end of the month.
          </li>
          {EXPORTS_RULE.en}
          <li>
            If processing fails for a technical reason on our side, or a video contains no or hardly any speech
            (less than 10 seconds), the minutes are credited back automatically.
          </li>
          <li>
            If processing takes an unusual amount of computing power for one account, new uploads and exports may
            pause for some time. CleoCuts then tells you from when on they work again.
          </li>
        </Ul>

        <H>9. Ending use</H>
        <p>
          You can stop using CleoCuts and delete your projects at any time. We may withdraw an approval at any time.
          New uploads and exports then no longer work; you can still view and edit your projects and download
          finished videos until they are deleted (section 7). We may end your use altogether with 30&nbsp;days&apos;
          notice, or without notice for serious violations of sections 5 or 6.
        </p>
      </>
    ) : (
      <>
        <H>8. Price</H>
        <p>
          CleoCuts is free during the open beta. There are no paid plans yet; before you can buy one, we will
          publish separate terms for it.
        </p>

        <H>9. Ending use</H>
        <p>
          You can stop using CleoCuts and delete your projects at any time. We may end your use with 30&nbsp;days&apos;
          notice, or without notice for serious violations of sections 5 or 6.
        </p>
      </>
    )}

    <H>{AFTER_PLANS}. Liability</H>
    <p>
      We are liable without limitation for intent and gross negligence and for injury to life, body or health.
      For slight negligence we are only liable for breach of essential contractual obligations, limited to the
      typical, foreseeable damage. Liability under the Product Liability Act remains unaffected.
    </p>

    <H>{AFTER_PLANS + 1}. Changes</H>
    <p>
      {PLANS_LIVE
        ? "We may change these terms with reasonable notice (for example by e-mail). If you do not agree, you can cancel before the change takes effect."
        : "If we change these terms, we announce it on the website. The new version applies to uploads after the change."}
    </p>

    <H>{AFTER_PLANS + 2}. Final provisions</H>
    <p>
      German law applies, excluding the UN Convention on Contracts for the International Sale of Goods; mandatory
      consumer protection rules of the country where you live remain unaffected. Contact:{" "}
      <Mail address={OPERATOR.email} />
    </p>
  </>
);

// Always available — the beta takes uploads without accounts too.
export default function TermsPage() {
  return <LegalPage doc="terms" de={German} en={English} />;
}
