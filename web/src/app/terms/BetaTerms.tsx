/**
 * The terms of the beta, in German and English: what holds while no plans are
 * sold (./page). With accounts on that is the closed beta, also in a build
 * that already speaks of plans: the server sells none yet.
 *
 * § 7 is the storage rule being on (CLEO_STORAGE_RULE=on, the same with
 * accounts off); with accounts on § 8 names what the server refuses at its
 * defaults (lib/legal STORAGE_DAYS, VIDEO_RULES, BETA_GRANT).
 */
import Link from "next/link";
import { H, LegalTitle, Mail, Ul } from "@/components/legal/LegalPage";
import { AUTH_ENABLED } from "@/lib/auth";
import { BETA_GRANT, OPERATOR, STORAGE_DAYS, VIDEO_RULES } from "@/lib/legal";
import { AGE_TO_STORAGE, FINAL, LIABILITY, SCOPE, SERVICE } from "./general";

export const BETA_DE = (
  <>
    <LegalTitle lang="de" title="Nutzungsbedingungen" subtitle="Beta-Fassung" doc="terms" />

    <H>1. Geltungsbereich</H>
    <p>
      Diese Bedingungen gelten für die Nutzung von CleoCuts (cleocuts.com), betrieben von {OPERATOR.name} (Angaben
      im <Link href="/imprint" className="underline underline-offset-2">Impressum</Link>). Abweichende Bedingungen
      von Nutzern gelten nicht.{" "}
      {AUTH_ENABLED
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

    {AUTH_ENABLED ? (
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
          <li>
            Jedes Video kannst du {VIDEO_RULES.exports}-mal exportieren. Fehlgeschlagene und abgebrochene Exporte zählen
            nicht. Danach kannst du das fertige Video weiter herunterladen, bis es gelöscht wird (Abschnitt 7). Für eine
            neue Version lädst du das Video noch einmal hoch; seine Länge zählt dann erneut.
          </li>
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

    <H>10. Haftung</H>
    <p>
      Wir haften unbeschränkt für Vorsatz und grobe Fahrlässigkeit sowie für Schäden aus der Verletzung von
      Leben, Körper oder Gesundheit. Bei leichter Fahrlässigkeit haften wir nur für die Verletzung wesentlicher
      Vertragspflichten und begrenzt auf den typischen, vorhersehbaren Schaden. Die Haftung nach dem
      Produkthaftungsgesetz bleibt unberührt.
    </p>

    <H>11. Änderungen</H>
    <p>
      Ändern wir diese Bedingungen, kündigen wir das auf der Website an. Die neue Fassung gilt für Uploads nach der
      Änderung.
    </p>

    <H>12. Schlussbestimmungen</H>
    <p>
      Es gilt deutsches Recht unter Ausschluss des UN-Kaufrechts; zwingende Verbraucherschutzvorschriften des
      Staates, in dem du lebst, bleiben unberührt. Kontakt: <Mail address={OPERATOR.email} />
    </p>
  </>
);

export const BETA_EN = (
  <>
    <LegalTitle lang="en" title="Terms of service" subtitle="Beta version" doc="terms" />

    <H>1. Scope</H>
    <p>
      {SCOPE}{" "}
      {AUTH_ENABLED
        ? "CleoCuts is in a closed beta: only accounts whose e-mail address we have approved can upload and export videos. There is no claim to approval."
        : "CleoCuts is in an open beta."}{" "}
      The contract for using CleoCuts is concluded when you upload a
      video; the upload screen points you to these terms when you do.
    </p>

    <H>2. The service</H>
    <p>
      {SERVICE} During the beta, features may change and the service may be unavailable at times; there is no claim to
      a particular availability.
    </p>

    {AGE_TO_STORAGE}

    {AUTH_ENABLED ? (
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
          <li>
            You can export each video {VIDEO_RULES.exports}&nbsp;times. Failed and cancelled exports don&apos;t count.
            After that you can still download the finished video until it is deleted (section 7). For a new version you
            upload the video again; its length then counts again.
          </li>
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

    <H>10. Liability</H>
    {LIABILITY}

    <H>11. Changes</H>
    <p>
      If we change these terms, we announce it on the website. The new version applies to uploads after the change.
    </p>

    <H>12. Final provisions</H>
    {FINAL}
  </>
);
