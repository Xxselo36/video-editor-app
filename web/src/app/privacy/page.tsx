import { pageMetadata } from "@/lib/seo";
import { H, LegalPage, LegalTitle, Mail, Ul } from "@/components/legal/LegalPage";
import {
  BACKUP_KEEP_DAYS,
  EVENTS_KEEP_DAYS,
  MODAL_KEEP_DAYS,
  OPERATOR,
  PROCESSORS,
  SERVER_LOG_KEEP_DAYS,
  STORAGE_DAYS,
  TRANSFER_BASIS,
  type ProcessorWhen,
} from "@/lib/legal";
import { AUTH_ENABLED, BILLING_COPY } from "@/lib/auth";
import { ERROR_REPORTING_ENABLED } from "@/lib/errorReporting";
import { ANALYTICS_ENABLED } from "@/lib/analytics";

export const generateMetadata = pageMetadata({
  path: "/privacy",
  title: "Privacy policy – Datenschutz",
  description: "How CleoCuts processes your videos and data: purposes, service providers, storage periods and your rights.",
});

/*
 * DRAFT — what this page says of paid plans is a draft that a lawyer must
 * review before they go live: Stripe's role (independent controller vs.
 * partly our processor under the Stripe DPA), the controlling Stripe entity
 * for EU buyers and the transfers to the USA and India. Stripe/Link is an
 * independent controller, so it stays out of the Art. 28 processor list
 * (PROCESSORS in lib/legal.ts).
 *
 * What we store of a sale is backend/contracts.py COLUMNS: orders with the
 * texts and ticks of their page, contracts with the buyer's name and e-mail
 * address (the billing address stays with Stripe), declarations as they were
 * typed, refunds, a copy of every mail and its files. Nothing deletes any of
 * it, also not with the account (backend/account_deletion.py, which says what
 * goes and what stays), so § 4 names what it is kept for and no number of
 * days of ours.
 */

// Build-time switches (NEXT_PUBLIC_*): the policy describes only what is
// switched on — accounts (Clerk) with the closed beta's list, paid plans
// (Stripe Managed Payments, sold through Link; so the web needs
// NEXT_PUBLIC_BILLING_ENABLED before the backend sells any, DEPLOY.md
// 7.1), error reports (Sentry), cookieless analytics.
//
// The closed beta's list (backend/accounts.py beta_emails) also holds
// addresses of people without an account yet. TODO(owner/lawyer): say
// where they come from (Art. 14(2)(f) GDPR), and delete the list when the
// closed beta ends: nothing does that by itself.
const ON: Record<ProcessorWhen, boolean> = {
  always: true,
  accounts: AUTH_ENABLED,
  plans: BILLING_COPY,
  errorReports: ERROR_REPORTING_ENABLED,
  analytics: ANALYTICS_ENABLED,
};
const processors = PROCESSORS.filter((p) => ON[p.when]);
const PLANS_LIVE = BILLING_COPY;

/** External link in the legal text (Link's privacy notice). */
function Ext({ href, children }: { href: string; children: React.ReactNode }) {
  return (
    <a href={href} className="underline underline-offset-2">
      {children}
    </a>
  );
}

const LINK_PRIVACY = "https://link.com/privacy";

function Controller({ lang }: { lang: "de" | "en" }) {
  const o = OPERATOR;
  return (
    <p>
      {o.name}
      {o.representative && `, ${o.representative}`}, {o.street}, {o.postcode} {o.city}, {o.country[lang]} ·{" "}
      <Mail address={o.email} />
    </p>
  );
}

function Processors({ lang }: { lang: "de" | "en" }) {
  return (
    <Ul>
      {processors.map((p) => (
        <li key={p.name}>
          <b>{p.name}</b> ({p.company[lang]}): {p.purpose[lang]}. {lang === "de" ? "Daten" : "Data"}: {p.data[lang]}.{" "}
          {lang === "de" ? "Übermittlung in die USA" : "Transfer to the USA"}: {TRANSFER_BASIS[p.transfer][lang]}.
        </li>
      ))}
    </Ul>
  );
}

const German = (
  <>
    <LegalTitle lang="de" title="Datenschutzerklärung" doc="privacy" />

    <H>1. Verantwortlicher</H>
    <Controller lang="de" />

    <H>2. Was wir verarbeiten und wofür</H>
    <Ul>
      <li>
        <b>Deine hochgeladenen Videos</b> (Bild und Ton), um sie zu schneiden, ein Transkript und Untertitel zu
        erstellen und das fertige Video zu rendern.
      </li>
      <li>
        <b>Der Bildausschnitt (SmartCam)</b>: Muss dein Video für das gewählte Format zugeschnitten werden (etwa ein
        Querformat-Video für 9:16, die Voreinstellung), erkennt eine Software automatisch, wo im Bild Gesichter sind,
        und richtet den Ausschnitt danach aus. Dabei wird niemand identifiziert, und es werden keine Gesichtsdaten gespeichert –
        nur das zugeschnittene Video.
      </li>
      <li>
        <b>Projektdaten und Bearbeitungen</b>: der Dateiname deines Videos, der Name, den du deinem Projekt gibst, das
        Transkript, deine Bearbeitungen im Editor (Schnitte, Effekte, Untertiteltext) und der Text für deinen Post
        (unser Vorschlag und deine Änderungen daran).
      </li>
      <li>
        <b>Technische Daten</b>, die für den Betrieb nötig sind: IP-Adresse, Browser, Zeitpunkt der Anfragen
        (Server-Logs), sowie eine Verarbeitungsstatistik je Auftrag (Beginn, Ende, Dauer, Fehlercode — ohne
        Inhalte), mit der wir die Zuverlässigkeit messen.
      </li>
      <li>
        <b>Probleme beim Hochladen</b>: Muss ein Teil eines Uploads wiederholt werden, schlägt er fehl oder wird ein
        Upload fortgesetzt, schickt dein Browser uns technische Angaben dazu (etwa welcher Teil, wie oft versucht,
        wie lange, wie viel schon hochgeladen war, Fehlercode) samt der Browserkennung (Browser und Betriebssystem, je
        nach Browser oder App auch Gerätemodell) und einer zufälligen Kennung des Uploads. Sie landen{AUTH_ENABLED && " mit deiner Kontokennung"} in den Server-Logs, damit wir
        Upload-Fehler finden.
      </li>
      <li>
        <b>Deine Antwort auf die Frage nach dem Export</b> (freiwillig): ob du das Video danach noch woanders
        schneiden musstest und, wenn du magst, was du geändert hast (höchstens 300 Zeichen), zusammen mit der
        Kennung des Projekts{AUTH_ENABLED && " und deines Kontos"}. Damit sehen wir, wie gut unsere Schnitte passen.
      </li>
      <li>
        <b>Stimmtest</b> (optional): siehe Abschnitt 5.
      </li>
      {ERROR_REPORTING_ENABLED && (
        <li>
          <b>Fehlerberichte</b>: Wenn die Website in deinem Browser oder unser Server bei der Verarbeitung einen
          Fehler hat, ein technischer Bericht (Fehlermeldung, Seitenadresse ohne Parameter, Browser,
          Betriebssystem, Sprache und Zeitzone, die Klicks, Seitenwechsel und Anfragen kurz vor dem Fehler) sowie
          je Seitenaufruf ein anonymer Sitzungsvermerk (Start, abgestürzt ja/nein, Version, Browser), aus dem wir
          die Absturzrate berechnen. Berichte enthalten keine Videoinhalte und keine Kontodaten; IP-Adressen
          werden nicht gespeichert.
        </li>
      )}
      {ANALYTICS_ENABLED && (
        <li>
          <b>Reichweitenmessung</b> ohne Cookies: Seitenaufrufe und einzelne Aktionen (z. B. „Upload gestartet“,
          „Export fertig“), ohne Seitenparameter. Es werden keine Cookies gesetzt und keine Kennung in deinem
          Browser gespeichert; Besucher werden nur über einen täglich wechselnden Hashwert unterschieden, eine
          seitenübergreifende Verfolgung findet nicht statt.
        </li>
      )}
      {AUTH_ENABLED && (
        <>
          <li>
            <b>Dein Konto</b>: E-Mail-Adresse, Anmeldemethode und Sitzungsdaten, damit du dich anmelden und deine
            Projekte auf jedem Gerät finden kannst; deine Projektliste (Dateiname, Einstellungen, Daten) liegt mit
            deinem Konto auf unserem Server, ebenso deine zuletzt gewählten Upload-Einstellungen, deine
            Untertitelstile und wann du CleoCuts zuletzt genutzt hast.
          </li>
          <li>
            <b>Nutzung deines Kontos</b>: wie viele Videominuten du je Monat hochlädst, wie oft du ein Video
            exportierst und was die Verarbeitung deiner Videos bei unseren Dienstleistern kostet. Damit zählen wir deine
            Minuten und Exporte und verhindern, dass ein einzelnes Konto den Dienst für alle ausbremst.
          </li>
          <li>
            <b>Beta-Liste</b>: Für die geschlossene Beta führen wir in unserer Datenbank eine Liste der E-Mail-Adressen,
            die wir freigeschaltet haben – auch von Personen, die noch kein Konto haben. Zu jeder Adresse speichern
            wir, wann wir sie eingetragen haben, gegebenenfalls eine kurze Notiz von uns und, sobald sich jemand damit
            anmeldet, das Konto und wann es CleoCuts zum ersten und zum letzten Mal genutzt hat. Wir brauchen die Liste, um zu
            prüfen, wer Videos hochladen darf, und um die Beta-Minuten zu zählen. Rechtsgrundlage ist unser
            berechtigtes Interesse, die Beta auf freigeschaltete Personen zu begrenzen (Art. 6 Abs. 1 lit. f DSGVO).
            Wie lange eine Adresse darauf steht und wie du dich streichen lässt, steht in Abschnitt 4.
          </li>
          {PLANS_LIVE && (
            <>
              <li>
                <b>Bestellungen und Verträge</b>: Bestellst du einen Tarif, speichern wir mit deinem Konto, was du wann
                bestellt hast, die Texte und Häkchen der Bestellseite, deine E-Mail-Adresse und den ganzen Vertrag als
                PDF. Von Stripe kommen dein Name und die E-Mail-Adresse von der Kasse dazu, außerdem der bezahlte
                Zeitraum und der Stand der Zahlungen und Erstattungen. Damit erfüllen wir den Vertrag und können ihn
                belegen.
              </li>
              <li>
                <b>Kündigungen und Widerrufe</b>: was du in den Formularen angibst (Name, E-Mail-Adresse, Vertrag; bei
                einer Kündigung auch Art, Grund und gewünschtes Ende), wann es bei uns ankam, was daraus folgte und,
                wenn du angemeldet warst, dein Konto. Beide Formulare gehen auch ohne Anmeldung. Wir brauchen die
                Angaben, um deine Erklärung zuzuordnen, auszuführen und dir den Eingang zu bestätigen.
              </li>
              <li>
                <b>E-Mails zum Vertrag</b>: Von jeder E-Mail zu Bestellung, Vertrag, Kündigung und Widerruf behalten wir
                eine Kopie mit Empfänger und Zeitpunkt, um zu belegen, was wir dir geschickt haben.
              </li>
            </>
          )}
        </>
      )}
    </Ul>
    <p className="mt-2">
      Rechtsgrundlagen: die Erbringung des von dir angeforderten Dienstes (Art. 6 Abs. 1 lit. b DSGVO)
      {PLANS_LIVE &&
        ", unsere gesetzlichen Pflichten, Bestellung, Kündigung und Widerruf zu bestätigen und Abrechnungsdaten aufzubewahren (Art. 6 Abs. 1 lit. c DSGVO)"}{" "}
      und unser berechtigtes Interesse an einem sicheren, zuverlässigen Betrieb
      {PLANS_LIVE && ", am Nachweis von Verträgen und Erklärungen"}
      {(ERROR_REPORTING_ENABLED || ANALYTICS_ENABLED) && ", an der Fehleranalyse und an einer datensparsamen Reichweitenmessung"}{" "}
      sowie daran, den Dienst mit deinen freiwilligen Antworten zu verbessern (Art. 6 Abs. 1 lit. f DSGVO).
    </p>

    <H>3. Dienstleister (Auftragsverarbeiter)</H>
    <p className="mb-2">
      Für den Dienst setzen wir die folgenden Anbieter ein. Sie verarbeiten die Daten nur in unserem Auftrag und
      nach unseren Weisungen (Art. 28 DSGVO).
    </p>
    <Processors lang="de" />
    <p className="mt-2">
      Bei jedem Anbieter steht, worauf sich die Übermittlung in die USA stützt: auf das EU-US Data Privacy
      Framework, nach dem der Anbieter zertifiziert ist (Angemessenheitsbeschluss der EU-Kommission, Art. 45
      DSGVO), oder auf die EU-Standardvertragsklauseln (Art. 46 Abs. 2 lit. c DSGVO, Durchführungsbeschluss (EU)
      2021/914 der Kommission) als Teil des Auftragsverarbeitungsvertrags mit dem Anbieter. Eine Kopie der
      Standardvertragsklauseln erhältst du auf Anfrage an <Mail address={OPERATOR.email} />.
    </p>
    {PLANS_LIVE && (
      <p className="mt-2">
        <b>Zahlungen.</b> Einen Tarif bestellst du bei uns und bezahlst ihn über Stripe Managed Payments („Sold through
        Link“): Sold through Link, LLC (Link, ein Unternehmen von Stripe, USA) verkauft dir das Abo in unserem Auftrag,
        bucht den Preis in eigenem Namen ab, führt die Umsatzsteuer ab und stellt dir die Rechnung aus. Deine
        Zahlungsdaten (Name, E-Mail-Adresse, Rechnungsanschrift, Zahlungsmittel, Steuerangaben) gibst du an der Kasse
        direkt bei Stripe ein. Stripe verarbeitet sie als eigener Verantwortlicher nach der{" "}
        <Ext href={LINK_PRIVACY}>Datenschutzerklärung von Link</Ext>; für Personen in der EU ist das die Stripe
        Technology Company Limited, Dublin, Irland. Damit Stripe die Zahlung deiner Bestellung zuordnen kann,
        übermitteln wir beim Öffnen der Kasse deine E-Mail-Adresse, den Tarif und interne Kennungen deines Kontos und
        deiner Bestellung, bei einer Kündigung oder einem Widerruf, dass das Abo endet und was du zurückbekommst (Art. 6
        Abs. 1 lit. b DSGVO). Von Stripe erhalten wir die Kontakt- und Bestelldaten deines Kaufs (etwa Name,
        E-Mail-Adresse, Rechnungsanschrift, Tarif und Abostatus) – nie deine vollständigen Kartendaten. Die
        Rechnungsanschrift speichern wir nicht selbst, sie bleibt bei Stripe. Stripe verarbeitet Daten auch in den USA
        und in Indien und stützt die Übermittlung auf die EU-Standardvertragsklauseln (Art. 46 Abs. 2 lit. c DSGVO)
        sowie, für Stripe, LLC, auf das EU-US Data Privacy Framework (Art. 45 DSGVO).
      </p>
    )}

    <H>4. Speicherdauer</H>
    <Ul>
      <li>
        <b>{STORAGE_DAYS.edit}&nbsp;Tage nach dem Hochladen</b> löschen wir dein hochgeladenes Video, die Vorschauen, das
        Transkript und deine Bearbeitungen. Hast du das Projekt bis dahin nie exportiert, löschen wir es ganz, auch
        Dateiname, Projektname und Post-Text.
      </li>
      <li>
        <b>{STORAGE_DAYS.keep}&nbsp;Tage nach dem letzten Export</b> löschen wir das fertige Video samt Bonus-Clips,
        Vorschaubild, Dateiname, Projektname, Post-Text und den Untertiteln als Datei (SRT, VTT).
      </li>
    </Ul>
    <p className="mt-2">
      Der genaue Tag steht am Projekt; bei älteren Projekten kann er später liegen. Gelöscht wird, wenn dieser Tag
      vorbei ist, in der Regel innerhalb von zwei Tagen danach. Du kannst ein Projekt jederzeit selbst löschen; es wird
      dann sofort von unseren Servern entfernt.{" "}
      {AUTH_ENABLED
        ? `Deine Projektliste liegt mit deinem Konto auf unserem Server und wird mit jedem Projekt gelöscht. Dein Konto kannst du jederzeit selbst löschen: in den Einstellungen unter „Deine Daten“. Dann löschen wir umgehend deine Anmeldung, alle Projekte und Videos, deine gemerkten Einstellungen, die gezählten Videominuten und deinen Eintrag auf der Beta-Liste (dazu unten mehr).${PLANS_LIVE ? " Läuft noch ein Tarif, endet er damit." : ""} Nur die Kennung des Kontos, ohne Namen und Adresse, merken wir uns noch zwei Tage, damit nichts davon wieder auftaucht. Du kannst uns auch schreiben (${OPERATOR.email}): Dann löschen wir es für dich.`
        : "Welche Projekte deine sind, merkt sich nur dein Browser (lokaler Speicher); löschst du die Websitedaten, ist diese Liste weg – die Projekte selbst bleiben auf unserem Server, bis sie wie oben beschrieben gelöscht werden."}{" "}
      Die Verarbeitungsstatistik{AUTH_ENABLED && ", die Verarbeitungskosten je Konto"} und deine Antworten auf die Frage nach dem Export werden nach {EVENTS_KEEP_DAYS}{" "}
      Tagen gelöscht, auch wenn du das Projekt{AUTH_ENABLED && " oder dein Konto"} vorher löschst.
      {AUTH_ENABLED && " Löschst du dein Konto, steht bei den Kosten nicht mehr, von wem sie sind."} Server-Logs löschen unsere
      Hosting-Anbieter automatisch, spätestens nach {SERVER_LOG_KEEP_DAYS} Tagen. Den Ton für die Spracherkennung und
      das Transkript kann Modal nach dem Rechnen noch bis zu {MODAL_KEEP_DAYS} Tage verschlüsselt aufheben und löscht
      sie dann. Unsere Datenbank sichern wir jede Nacht. Was
      wir aus ihr löschen, steht noch bis zu {BACKUP_KEEP_DAYS} Tage in diesen Sicherungskopien und wird dann
      auch dort gelöscht; Videos sind darin nicht enthalten.
    </p>
    {AUTH_ENABLED && (
      <p className="mt-2">
        <b>Beta-Liste.</b> Eine freigeschaltete E-Mail-Adresse bleibt auf der Liste, bis die geschlossene Beta endet,
        du dein Konto löschst oder dich streichen lässt. Zum Streichen schreib uns an{" "}
        <Mail address={OPERATOR.email} />: Wir löschen den Eintrag dann umgehend. Mit der Adresse gehen danach keine
        neuen Uploads und Exporte mehr; deine Projekte bleiben, bis sie wie oben beschrieben gelöscht werden. Minuten und
        Kosten zählen je Eintrag, nicht je Konto. Nutzt inzwischen ein anderes Konto denselben Eintrag, etwa mit deiner
        Gmail-Adresse in anderer Schreibweise, bleibt er deshalb stehen, wenn du deines löschst. Dort zählt dann höchstens
        einen Monat lang weiter, wie viele Videominuten du verbraucht hast und was ihre Verarbeitung gekostet hat, ohne
        Kennung deines Kontos.
      </p>
    )}
    {PLANS_LIVE && (
      <p className="mt-2">
        {/* Explicit space: the compiler drops it before a multi-line text
            with an entity in it. */}
        <b>Verträge.</b>{" "}
        Bestellungen, Verträge, Kündigungen, Widerrufe, Erstattungen und die E-Mails dazu behalten wir als Nachweis,
        auch wenn dein Konto gelöscht ist: solange daraus noch Ansprüche entstehen können und das Gesetz es verlangt
        (Unterlagen für die Steuer bis zu zehn Jahre, §&nbsp;147&nbsp;AO). Das gilt auch für eine Kündigung oder einen Widerruf,
        zu dem wir keinen Vertrag finden. Endet dein Vertrag, löschen wir deine Projekte frühestens 30&nbsp;Tage danach. Nach
        einem Widerruf kann es eine Pause geben, bis du wieder bestellen kannst. Ob sie gilt, sehen wir an der
        E-Mail-Adresse der Bestellung, auch wenn das Konto von damals gelöscht ist.
      </p>
    )}

    <H>5. Stimmtest</H>
    <p>
      Der optionale Stimmtest nutzt die eingebaute Spracherkennung deines Browsers. Je nach Browser schickt der
      Browser deine Sprache dafür an Server seines Herstellers — in Chrome und anderen Chromium-Browsern an Google
      (Google LLC, USA), in Safari an Apple — nach dessen Bedingungen. Mikrofon (und, falls der Test sie
      anfragt, die Kamera) werden nur live in deinem Browser verwendet; CleoCuts erhält keine Aufnahme und
      speichert nichts davon. Du musst den Stimmtest nicht nutzen, um CleoCuts zu verwenden.
    </p>

    <H>6. Kontakt per E-Mail</H>
    <p>
      Schreibst du uns eine E-Mail – etwa mit einer Frage, einer Anfrage zu deinen Daten oder einer Meldung
      rechtswidriger Inhalte&nbsp;–, verarbeiten wir deine E-Mail-Adresse, deine Nachricht und was du uns darin
      mitteilst, um dein Anliegen zu bearbeiten und dir zu antworten. Rechtsgrundlage ist die Erfüllung unseres
      Vertrags mit dir oder dessen Anbahnung (Art. 6 Abs. 1 lit. b DSGVO), sonst unser berechtigtes Interesse,
      Anfragen zu beantworten (Art. 6 Abs. 1 lit. f DSGVO); bei Meldungen nach dem Digital Services Act unsere
      Pflicht, sie zu bearbeiten (Art. 6 Abs. 1 lit. c DSGVO in Verbindung mit Art. 16 DSA). Ist dein Anliegen
      erledigt, löschen wir die Nachricht, es sei denn, eine gesetzliche Aufbewahrungspflicht verlangt, sie
      aufzuheben.
    </p>

    <H>7. Cookies und lokaler Speicher</H>
    <p>
      Wir verwenden keine Werbe- oder Tracking-Cookies. Auf deinem Gerät hält der lokale Speicher deines Browsers
      deine Projektliste, deine Spracheinstellung (auch im Cookie <code>cleo_lang</code>), deine zuletzt gewählten
      Upload-Einstellungen, deinen als Standard gespeicherten Untertitelstil, Angaben zum Fortsetzen unterbrochener
      Uploads und kleine technische Vermerke, etwa ob du die Editor-Tour schon gesehen hast. Änderungen im Editor,
      die unser Server noch nicht bestätigt hat, hält dein Browser dort ebenfalls fest, damit nichts verloren
      geht: Sobald der Server sie bestätigt, werden sie gelöscht; älter als eine Woche gelten sie nicht mehr und
      werden beim nächsten Öffnen des Projekts gelöscht; löschst du das Projekt, verschwinden sie sofort. Das ist
      für den von dir genutzten Dienst erforderlich (§ 25 Abs. 2 Nr. 2 TDDDG).
    </p>
    {AUTH_ENABLED && (
      <p className="mt-2">
        Die Anmeldung setzt technisch notwendige Cookies unseres Anmeldedienstes Clerk (etwa{" "}
        <code>__session</code> und <code>__client_uat</code>), die dich angemeldet halten. Sie werden nicht zum
        Tracking verwendet. Legst du ein Konto an, kann Clerk prüfen, ob ein Mensch davorsitzt; dein Browser lädt
        diese Prüfung (Turnstile) von Cloudflare.
        {PLANS_LIVE &&
          " Der Checkout und das Kundenportal von Stripe sowie dein Link-Konto auf link.com setzen beim Öffnen eigene Cookies nach den Regeln von Stripe."}
      </p>
    )}

    <H>8. Keine automatisierten Entscheidungen</H>
    <p>
      Die KI-Schritte (Transkript, Schnitte, Untertitel, der 9:16-Ausschnitt) bereiten dein Video vor; du prüfst
      und änderst das Ergebnis im Editor. Eine automatisierte Entscheidung mit rechtlicher Wirkung für dich
      (Art. 22 DSGVO) findet nicht statt.
    </p>

    <H>9. Deine Rechte</H>
    <p>
      Du hast das Recht auf Auskunft (Art. 15 DSGVO), Berichtigung (Art. 16), Löschung (Art. 17), Einschränkung
      der Verarbeitung (Art. 18) und Datenübertragbarkeit (Art. 20). Einer Verarbeitung auf Grundlage unseres
      berechtigten Interesses kannst du jederzeit widersprechen (Art. 21). Außerdem kannst du dich bei einer
      Datenschutz-Aufsichtsbehörde beschweren (Art. 77), insbesondere in dem Mitgliedstaat deines Aufenthaltsorts.
      Kontakt: <Mail address={OPERATOR.email} />
    </p>

    <H>10. Änderungen</H>
    <p>
      Wir passen diese Erklärung an, wenn sich der Dienst oder die Rechtslage ändert. Es gilt die jeweils hier
      veröffentlichte Fassung.
    </p>
  </>
);

const English = (
  <>
    <LegalTitle lang="en" title="Privacy policy" doc="privacy" />

    <H>1. Controller</H>
    <Controller lang="en" />

    <H>2. What we process and why</H>
    <Ul>
      <li>
        <b>Videos you upload</b> (image and audio), to cut them, create a transcript and captions, and render the
        finished video.
      </li>
      <li>
        <b>The crop (SmartCam)</b>: if your video has to be cropped to the format you choose (for example a
        landscape video for 9:16, the default), software automatically detects where faces are in the picture and
        aligns the crop with them. Nobody is identified and no face data is kept — only the cropped video.
      </li>
      <li>
        <b>Project data and edits</b>: the file name of your video, the name you give the project, the transcript,
        the edits you make in the editor (cuts, effects, caption text) and the text for your post (our suggestion and
        your changes to it).
      </li>
      <li>
        <b>Technical data</b> needed to run the service: IP address, browser and time of requests (server logs),
        and processing statistics per job (start, end, duration, error code — no content) that we use to measure
        reliability.
      </li>
      <li>
        <b>Upload problems</b>: if part of an upload has to be sent again, fails, or an upload is resumed, your
        browser sends us technical details about it (such as which part, how many tries, how long, how much was
        uploaded already, the error code) along with the user agent of your browser (browser and operating system
        and, depending on the browser or app, the device model) and a random id of the upload. They go into the
        server logs
        {AUTH_ENABLED && " with your account id"} so we can find upload errors.
      </li>
      <li>
        <b>Your answer to the question after an export</b>{" "}(optional): whether you had to edit the video
        anywhere else and, if you like, what you changed (at most 300 characters), together with the project&apos;s id
        {AUTH_ENABLED && " and your account id"}. It shows us how well our cuts fit.
      </li>
      <li>
        <b>Voice test</b> (optional): see section 5.
      </li>
      {ERROR_REPORTING_ENABLED && (
        <li>
          <b>Error reports</b>: if the website fails in your browser or our server fails while processing your
          video, a technical report (the error message, the page address without parameters, browser, operating
          system, language and time zone, the clicks, page changes and requests just before the error), plus one
          anonymous session record per page load (started, crashed or not, version, browser) from which we
          compute the crash rate. Reports contain no video content and no account data; IP addresses are not
          stored.
        </li>
      )}
      {ANALYTICS_ENABLED && (
        <li>
          <b>Usage statistics</b> without cookies: page views and single actions (such as “upload started”,
          “export done”), without page parameters. No cookies are set and no identifier is stored in your
          browser; visitors are only told apart by a hash that changes daily, and nothing tracks you across
          sites.
        </li>
      )}
      {AUTH_ENABLED && (
        <>
          <li>
            <b>Your account</b>: e-mail address, sign-in method and session data, so you can sign in and find your
            projects on every device; your list of projects (file name, settings, dates) is stored with your
            account on our server, and so are the upload settings you chose last, your caption styles and when you
            last used CleoCuts.
          </li>
          <li>
            <b>Use of your account</b>: how many minutes of video you upload each month, how often you export a video
            and what processing your videos costs at our service providers. We use this to count your minutes and
            exports and to keep a single account from slowing the service down for everyone.
          </li>
          <li>
            <b>Beta list</b>: for the closed beta we keep, in our database, a list of the e-mail addresses we have
            approved — including those of people who have no account yet. With each address we store when we added
            it, a short note of ours if there is one and, once someone signs in with it, the account and when it
            first and last used CleoCuts. We need the list to check who may upload videos and to count the beta
            minutes. The legal basis is our legitimate interest in limiting the beta to approved people (Art.
            6(1)(f) GDPR). Section 4 says how long an address stays on it and how to be taken off.
          </li>
          {PLANS_LIVE && (
            <>
              <li>
                <b>Orders and contracts</b>: if you order a plan, we store with your account what you ordered and when,
                the texts and ticks of the order page, your e-mail address and the whole contract as a PDF. From Stripe
                we add your name and the e-mail address you gave at checkout, the paid period and the state of payments
                and refunds. We use this to perform the contract and to be able to prove it.
              </li>
              <li>
                <b>Cancellations and withdrawals</b>: what you enter in the forms (name, e-mail address, contract; for a
                cancellation also its type, reason and the end you want), when it reached us, what followed from it and,
                if you were signed in, your account. Both forms also work without signing in. We need the details to
                match your declaration, carry it out and confirm that we received it.
              </li>
              <li>
                <b>E-mails about the contract</b>: of every e-mail about an order, a contract, a cancellation or a
                withdrawal we keep a copy with its recipient and time, to be able to prove what we sent you.
              </li>
            </>
          )}
        </>
      )}
    </Ul>
    <p className="mt-2">
      Legal bases: performance of the service you request (Art. 6(1)(b) GDPR)
      {PLANS_LIVE &&
        ", our legal obligations to confirm orders, cancellations and withdrawals and to keep billing records (Art. 6(1)(c) GDPR)"}{" "}
      and our legitimate interest in operating it securely and reliably
      {PLANS_LIVE && ", in being able to prove contracts and declarations"}
      {(ERROR_REPORTING_ENABLED || ANALYTICS_ENABLED) && ", in analysing errors and in privacy-friendly usage statistics"}{" "}
      as well as in improving the service with the answers you choose to give (Art. 6(1)(f) GDPR).
    </p>

    <H>3. Service providers (processors)</H>
    <p className="mb-2">
      We use the following providers to run the service. They process data only on our behalf and on our
      instructions (Art. 28 GDPR).
    </p>
    <Processors lang="en" />
    <p className="mt-2">
      Each provider shows what the transfer to the USA is based on: the EU-US Data Privacy Framework, under
      which the provider is certified (adequacy decision of the European Commission, Art. 45 GDPR), or the EU
      Standard Contractual Clauses (Art. 46(2)(c) GDPR, Commission Implementing Decision (EU) 2021/914) as part
      of the data processing agreement with the provider. You can get a copy of the Standard Contractual Clauses
      on request at <Mail address={OPERATOR.email} />.
    </p>
    {PLANS_LIVE && (
      <p className="mt-2">
        <b>Payments.</b> You order a plan from us and pay for it through Stripe Managed Payments (“Sold through Link”):
        Sold through Link, LLC (Link, a Stripe company, USA) sells you the subscription on our behalf, charges the price
        in its own name, remits VAT and issues the invoice. You enter your payment data (name, e-mail address, billing
        address, payment method, tax details) directly with Stripe at checkout. Stripe processes it as an independent
        controller under <Ext href={LINK_PRIVACY}>Link&apos;s privacy notice</Ext>; for people in the EU that is Stripe
        Technology Company Limited, Dublin, Ireland. So that Stripe can match the payment to your order, we send it your
        e-mail address, the plan and internal ids of your account and your order when checkout opens, and with a
        cancellation or a withdrawal, that the subscription ends and what you get back (Art. 6(1)(b) GDPR). From Stripe
        we receive the contact and order data of your purchase (such as name, e-mail address, billing address, plan and
        subscription status) – never your full card details. We don&apos;t store the billing address ourselves, it stays
        with Stripe. Stripe also processes data in the USA and India and bases the transfer on the EU Standard
        Contractual Clauses (Art. 46(2)(c) GDPR) and, for Stripe, LLC, the EU-US Data Privacy Framework (Art. 45 GDPR).
      </p>
    )}

    <H>4. Storage period</H>
    <Ul>
      <li>
        <b>{STORAGE_DAYS.edit}&nbsp;days after the upload</b> we delete the video you uploaded, the previews, the
        transcript and your edits. If you never exported the project by then, we delete all of it, including the file
        name, the project name and the post text.
      </li>
      <li>
        <b>{STORAGE_DAYS.keep}&nbsp;days after the last export</b> we delete the finished video with its bonus clips,
        preview picture, file name, project name, post text and the captions as a file (SRT, VTT).
      </li>
    </Ul>
    <p className="mt-2">
      The exact day is shown on the project; for older projects it can be later. We delete once that day is over,
      usually within two days. You can delete a project yourself at any time; it is then removed from our servers
      immediately.{" "}
      {AUTH_ENABLED
        ? `Your list of projects is stored with your account and removed together with each project. You can delete your account yourself at any time: in the settings, under “Your data”. We then delete without delay your sign-in, all projects and videos, your remembered settings, the counted minutes of video and your entry on the beta list (more on that below).${PLANS_LIVE ? " A plan that is still running ends with it." : ""} Only the account's id, without name or address, we remember for two more days, so that none of it comes back. You can also write to us (${OPERATOR.email}): we then delete it for you.`
        : "Which projects are yours is kept only in your browser (local storage); clearing the site data removes that list, but the projects themselves stay on our server until they are deleted as described above."}{" "}
      The processing statistics{AUTH_ENABLED && ", the processing costs per account"} and your answers to the question after an export are deleted after{" "}
      {EVENTS_KEEP_DAYS}{" "}days, even if you delete the project{AUTH_ENABLED && " or your account"} before.
      {AUTH_ENABLED && " Once you delete your account, the costs no longer say whose they are."} Our hosting providers delete server
      logs automatically, after {SERVER_LOG_KEEP_DAYS} days at the latest. Modal can keep the sound for the speech
      recognition and the transcript, encrypted, for up to {MODAL_KEEP_DAYS} days after computing, and then deletes
      them. We back up our database every night.
      Whatever we delete from it stays in these backups for up to {BACKUP_KEEP_DAYS} days and is then deleted
      there too; they contain no videos.
    </p>
    {AUTH_ENABLED && (
      <p className="mt-2">
        <b>Beta list.</b> An approved e-mail address stays on the list until the closed beta ends, you delete your
        account or you ask us to take it off. To have it taken off, write to{" "}
        <Mail address={OPERATOR.email} />: we then delete the entry without delay. The
        address can&apos;t be used for new uploads and exports after that; your projects stay until they are deleted
        as described above. Minutes and costs count per entry, not per account. If another account has been using the same
        entry since, for example with your Gmail address spelled another way, it therefore stays when you delete yours. It
        then goes on counting, for a month at most, how many minutes of video you used and what processing them cost,
        without your account&apos;s id.
      </p>
    )}
    {PLANS_LIVE && (
      <p className="mt-2">
        <b>Contracts.</b>{" "}
        We keep orders, contracts, cancellations, withdrawals, refunds and the e-mails about them as proof, even once
        your account is deleted: as long as claims can arise from them and the law requires it (tax records for up to
        ten years, §&nbsp;147 of the German Fiscal Code). That includes a cancellation or withdrawal for which we find no
        contract. When your contract ends, we delete your projects 30&nbsp;days after that at the earliest. After a withdrawal
        there can be a pause before you can order again. Whether it applies we tell by the e-mail address of the order,
        even if the account it was placed with is deleted.
      </p>
    )}

    <H>5. Voice test</H>
    <p>
      The optional voice test uses your browser&apos;s built-in speech recognition. Depending on the browser, it
      sends your speech to its maker&apos;s servers for that — in Chrome and other Chromium browsers to Google
      (Google LLC, USA), in Safari to Apple — under their terms. The microphone (and the camera, if the test asks
      for it) is used live in your browser only; CleoCuts receives no recording and stores nothing of it. You
      don&apos;t need the voice test to use CleoCuts.
    </p>

    <H>6. Contact by e-mail</H>
    <p>
      If you e-mail us — with a question, a request about your data or a notice of illegal content, for example&nbsp;—
      we process your e-mail address, your message and what you tell us in it, to deal with your request and
      answer you. The legal basis is the performance of our contract with you or steps before entering into it
      (Art. 6(1)(b) GDPR), otherwise our legitimate interest in answering enquiries (Art. 6(1)(f) GDPR); for
      notices under the Digital Services Act, our obligation to process them (Art. 6(1)(c) GDPR in conjunction
      with Art. 16 DSA). Once your request is settled, we delete the message, unless a statutory retention
      obligation requires us to keep it.
    </p>

    <H>7. Cookies and local storage</H>
    <p>
      We use no advertising or tracking cookies. On your device, your browser&apos;s local storage keeps your list
      of projects, your language setting (also in the <code>cleo_lang</code>{" "}cookie), your last-used upload
      settings, the caption style you saved as default, what is needed to resume an interrupted upload and small
      technical details, such as whether you have seen the editor tour. Changes in the editor that our server
      hasn&apos;t confirmed yet are kept there too, so nothing gets lost: they are deleted once the server confirms
      them; after a week they are no longer used and are deleted the next time you open the project; if you
      delete the project, they go at once. This is required for the service you use (§ 25(2) no. 2 TDDDG).
    </p>
    {AUTH_ENABLED && (
      <p className="mt-2">
        Signing in sets strictly necessary cookies of our sign-in provider Clerk (such as <code>__session</code>{" "}
        and <code>__client_uat</code>) that keep you signed in. They are not used for tracking.
        When you make an account, Clerk may check that you are a person; your browser loads that check (Turnstile)
        from Cloudflare.
        {PLANS_LIVE &&
          " Stripe's checkout and customer portal and your Link account at link.com set their own cookies under Stripe's rules when you open them."}
      </p>
    )}

    <H>8. No automated decisions</H>
    <p>
      The AI steps (transcript, cuts, captions, the 9:16 crop) prepare your video; you review and change the
      result in the editor. No automated decision with legal effect on you (Art. 22 GDPR) is made.
    </p>

    <H>9. Your rights</H>
    <p>
      You have the right to access (Art. 15 GDPR), rectification (Art. 16), erasure (Art. 17), restriction of
      processing (Art. 18) and data portability (Art. 20). You can object at any time to processing based on our
      legitimate interest (Art. 21). You can also lodge a complaint with a data protection supervisory authority
      (Art. 77), in particular in the member state where you live. Contact: <Mail address={OPERATOR.email} />
    </p>

    <H>10. Changes</H>
    <p>
      We update this policy when the service or the law changes. The version published here applies.
    </p>
  </>
);

export default function PrivacyPage() {
  return <LegalPage doc="privacy" de={German} en={English} />;
}
