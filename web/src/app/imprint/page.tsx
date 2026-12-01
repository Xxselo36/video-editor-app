import type { Metadata } from "next";
import Link from "next/link";
import { H, LegalPage, LegalTitle, Mail, Ul } from "@/components/legal/LegalPage";
import { NOTICE_MAIL, OPERATOR } from "@/lib/legal";

export const metadata: Metadata = {
  title: "Imprint – Impressum",
  description: "Legal notice (Impressum) of CleoCuts: operator, address and contact.",
};

// The operator data lives in lib/legal.ts (one place to fill in).
function Address({ lang }: { lang: "de" | "en" }) {
  const o = OPERATOR;
  return (
    <p>
      {o.name}
      {o.representative && (
        <>
          <br />
          {lang === "de" ? "Vertreten durch" : "Represented by"}: {o.representative}
        </>
      )}
      <br />
      {o.street}
      <br />
      {o.postcode} {o.city}
      <br />
      {o.country[lang]}
    </p>
  );
}

function Contact({ lang }: { lang: "de" | "en" }) {
  return (
    <p>
      {lang === "de" ? "E-Mail" : "E-mail"}: <Mail address={OPERATOR.email} />
      {OPERATOR.phone && (
        <>
          <br />
          {lang === "de" ? "Telefon" : "Phone"}: {OPERATOR.phone}
        </>
      )}
    </p>
  );
}

// CleoCuts stores what users upload: a hosting service under the Digital
// Services Act. Its contact point (Art. 11, 12) is the contact e-mail;
// notices of illegal content (Art. 16) go there too, and the terms (§ 6)
// say how they are handled.
const German = (
  <>
    <LegalTitle lang="de" title="Impressum" subtitle="Angaben gemäß § 5 DDG" doc="imprint" />
    <H>Anbieter</H>
    <Address lang="de" />
    <H>Kontakt</H>
    <Contact lang="de" />
    {OPERATOR.register && (
      <>
        <H>Registereintrag</H>
        <p>{OPERATOR.register}</p>
      </>
    )}
    {OPERATOR.vatId && (
      <>
        <H>Umsatzsteuer-Identifikationsnummer</H>
        <p>USt-IdNr. gemäß § 27a Umsatzsteuergesetz: {OPERATOR.vatId}</p>
      </>
    )}
    <H>Zentrale Kontaktstelle für Behörden und Nutzer nach Art. 11, 12 DSA</H>
    <p>
      E-Mail: <Mail address={OPERATOR.email} />
      <br />
      Sprachen: Deutsch, Englisch
    </p>
    <H id="melden" anchor="melden">
      Rechtswidrige Inhalte melden (Art. 16 DSA)
    </H>
    <p className="mb-2">
      Hältst du einen Inhalt auf CleoCuts für rechtswidrig, melde ihn uns per E-Mail an{" "}
      <Mail address={OPERATOR.email} /> – am einfachsten mit unserer{" "}
      <Mail address={OPERATOR.email} mail={NOTICE_MAIL.de}>
        Vorlage für die Meldung
      </Mail>
      . Gib darin bitte an:
    </p>
    <Ul>
      <li>den Link zum Projekt oder zum Video,</li>
      <li>warum der Inhalt rechtswidrig ist,</li>
      <li>
        deinen Namen und deine E-Mail-Adresse (bei Darstellungen sexuellen Missbrauchs von Kindern freiwillig),
      </li>
      <li>die Erklärung, dass du in gutem Glauben handelst und deine Angaben richtig und vollständig sind.</li>
    </Ul>
    <p className="mt-2">
      Wir bestätigen dir den Eingang deiner Meldung und teilen dir unsere Entscheidung mit. Wie wir Meldungen
      prüfen, steht in Abschnitt 6 der{" "}
      <Link href="/terms" className="underline underline-offset-2">
        Nutzungsbedingungen
      </Link>
      .
    </p>
    <H>Verantwortlich für den Inhalt nach § 18 Abs. 2 MStV</H>
    <p>{OPERATOR.name}, Anschrift wie oben.</p>
    <H>Verbraucherstreitbeilegung</H>
    <p>
      Wir sind nicht bereit und nicht verpflichtet, an Streitbeilegungsverfahren vor einer
      Verbraucherschlichtungsstelle teilzunehmen.
    </p>
  </>
);

const English = (
  <>
    <LegalTitle
      lang="en"
      title="Imprint"
      subtitle="Legal notice (Impressum) under § 5 of the German Digital Services Act (DDG)"
      doc="imprint"
    />
    <H>Operator</H>
    <Address lang="en" />
    <H>Contact</H>
    <Contact lang="en" />
    {OPERATOR.register && (
      <>
        <H>Commercial register</H>
        <p>{OPERATOR.register}</p>
      </>
    )}
    {OPERATOR.vatId && (
      <>
        <H>VAT ID</H>
        <p>VAT identification number under § 27a of the German VAT Act: {OPERATOR.vatId}</p>
      </>
    )}
    <H>Single point of contact for authorities and users under Art. 11, 12 DSA</H>
    <p>
      E-mail: <Mail address={OPERATOR.email} />
      <br />
      Languages: German, English
    </p>
    <H id="report" anchor="melden">
      Report illegal content (Art. 16 DSA)
    </H>
    <p className="mb-2">
      If you think content on CleoCuts is illegal, report it to us by e-mail at <Mail address={OPERATOR.email} />{" "}
      — easiest with our{" "}
      <Mail address={OPERATOR.email} mail={NOTICE_MAIL.en}>
        notice template
      </Mail>
      . Please include:
    </p>
    <Ul>
      <li>the link to the project or the video;</li>
      <li>why the content is illegal;</li>
      <li>your name and e-mail address (optional for child sexual abuse material);</li>
      <li>a statement that you act in good faith and that your information is accurate and complete.</li>
    </Ul>
    <p className="mt-2">
      We confirm that we received your notice and tell you our decision. How we review notices is set out in
      section 6 of the{" "}
      <Link href="/terms" className="underline underline-offset-2">
        terms of service
      </Link>
      .
    </p>
    <H>Responsible for the content under § 18(2) MStV</H>
    <p>{OPERATOR.name}, address as above.</p>
    <H>Consumer dispute resolution</H>
    <p>
      We are neither willing nor obliged to take part in dispute resolution proceedings before a consumer
      arbitration board.
    </p>
  </>
);

export default function ImprintPage() {
  return <LegalPage de={German} en={English} />;
}
