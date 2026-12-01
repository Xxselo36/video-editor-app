/**
 * The imprint's sections under the Digital Services Act. CleoCuts stores
 * what users upload, so it is a hosting service: its single point of
 * contact (Art. 11, 12) is the contact e-mail, and notices of illegal
 * content (Art. 16) go there too, with a prefilled template. How notices
 * are reviewed: terms § 6. Its own file, so the imprint page only gains
 * one import next to its metadata.
 */
import Link from "next/link";
import { NOTICE_MAIL, OPERATOR } from "@/lib/legal";
import { H, Mail, Ul } from "./LegalPage";

export function DsaSections({ lang }: { lang: "de" | "en" }) {
  return lang === "de" ? (
    <>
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
    </>
  ) : (
    <>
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
    </>
  );
}
