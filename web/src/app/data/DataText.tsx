/**
 * "Wo deine Daten liegen": where they are, how they are protected, and in
 * which formats a customer gets them (Art. 26 and 28 of the EU Data Act). The
 * terms for paid plans point here (backend/terms_text.py DATA_PAGE), and with
 * them the footer of the legal pages; before the sale there is no such page
 * (./DataTrial).
 *
 * Every sentence has to stay true:
 *   places    asked on 2026-12-23: Railway's region (the server, its
 *             database), Cloudflare's of both buckets ("weur"; it names no
 *             country). ops-inspect prints them under "places". No region is
 *             set for Modal, which computes in several (backend/modal_render.py,
 *             modal.com/docs/guide/region-selection).
 *   encrypted at rest as well, says each of them (docs.railway.com/enterprise/
 *             security, developers.cloudflare.com/r2/reference/data-security,
 *             modal.com/docs/guide/security).
 *   kept      MODAL_KEEP_DAYS, there.
 *   formats   downloads: MP4 (GET /jobs/{id}/download), the text to
 *             copy. On request: SRT and VTT (captions.srt, .vtt), what is
 *             stored, the edit document (backend/doc.py) and of the recording
 *             the working copy alone. The file that was uploaded is deleted
 *             once it is analysed (backend/main.py finalize_success).
 *   deleting  POST /me/delete (backend/account_deletion.py); the privacy
 *             policy says what stays, and how long.
 */
import Link from "next/link";
import { H, LegalPage, LegalTitle, Mail, Ul } from "@/components/legal/LegalPage";
import { DATA_TITLE, MODAL_KEEP_DAYS, OPERATOR } from "@/lib/legal";

const German = (
  <>
    <LegalTitle lang="de" title={DATA_TITLE.de} doc="data" />

    <H>In welchem Land</H>
    <p className="mb-2">Deine Videos und Projekte liegen in Westeuropa:</p>
    <Ul>
      <li>
        <b>Projekte, Konto und Verträge:</b> Unser Server und seine Datenbank stehen in den Niederlanden, beim Anbieter
        Railway. Für sie gilt niederländisches Recht.
      </li>
      <li>
        <b>Videos und Sicherungskopien:</b> Sie liegen beim Anbieter Cloudflare in der Region „Westeuropa“. Das genaue
        Land nennt Cloudflare nicht.
      </li>
      <li>
        <b>Verarbeitung:</b>{" "}
        Zum Auswerten und Exportieren geht dein Video an den Anbieter Modal. Seine Rechner stehen
        in mehreren Ländern, auch in den USA. Dort ist es nur, solange gerechnet wird. Den Ton und das Transkript kann
        Modal danach noch bis zu {MODAL_KEEP_DAYS}&nbsp;Tage aufheben, dann löscht es sie.
      </li>
    </Ul>
    <p className="mt-2">
      Unsere Dienstleister sind Unternehmen aus den USA. Die Liste steht in der{" "}
      <Link href="/privacy" className="underline underline-offset-2">Datenschutzerklärung</Link>.
    </p>

    <H>Wie wir sie schützen</H>
    <p>
      Deine Daten gehen nur verschlüsselt über die Leitung und liegen verschlüsselt auf dem Speicher. Mit jedem
      Dienstleister haben wir einen Vertrag zum Datenschutz.
    </p>
    <p className="mt-2">
      Verlangt eine Behörde außerhalb der EU Daten von uns, geben wir sie nur heraus, wenn das Recht der EU oder
      Deutschlands es erlaubt.
    </p>

    <H>In welchen Formaten du sie bekommst</H>
    <p className="mb-2">Das lädst du selbst herunter, sobald du exportiert hast:</p>
    <Ul>
      <li>
        <b>Fertige Videos und Bonus-Clips:</b> MP4
      </li>
      <li>
        <b>Text für deinen Post:</b> als Text zum Kopieren
      </li>
    </Ul>
    <p className="mt-4 mb-2">
      Das schicken wir dir kostenlos, wenn du uns an <Mail address={OPERATOR.email} /> schreibst:
    </p>
    <Ul>
      <li>
        <b>Aufnahmen:</b> als Arbeitskopie, MP4, höchstens 1080p, im Bildformat deines Projekts. Die Datei, die du
        hochgeladen hast, löschen wir, sobald sie ausgewertet ist.
      </li>
      <li>
        <b>Untertitel deiner fertigen Videos:</b> SRT und VTT
      </li>
      <li>
        <b>Projektdaten:</b> JSON. Darin stehen das Transkript (jedes Wort mit seiner Zeit in Sekunden), deine Schnitte
        und Effekte, der Stil deiner Untertitel und der Text für deinen Post.
      </li>
    </Ul>

    <H>Alles löschen</H>
    <p>
      Dein Konto löschst du jederzeit selbst: in den Einstellungen unter „Deine Daten“. Dann sind auch alle Projekte und
      Videos weg, und dein Tarif endet sofort. Lade vorher herunter, was du behalten willst. Was wir danach noch eine Weile
      behalten, etwa deinen Vertrag als Nachweis, steht in der{" "}
      <Link href="/privacy" className="underline underline-offset-2">Datenschutzerklärung</Link> unter „Speicherdauer“.
    </p>
  </>
);

const English = (
  <>
    <LegalTitle lang="en" title={DATA_TITLE.en} doc="data" />

    <H>In which country</H>
    <p className="mb-2">Your videos and projects are in Western Europe:</p>
    <Ul>
      <li>
        <b>Projects, account and contracts:</b> our server and its database are in the Netherlands, at the provider
        Railway. Dutch law applies to them.
      </li>
      <li>
        {/* Explicit space: the compiler drops it before a multi-line text
            with an entity in it. */}
        <b>Videos and backups:</b>{" "}
        they are at the provider Cloudflare, in its region “Western Europe”. Cloudflare doesn&apos;t name the exact
        country.
      </li>
      <li>
        <b>Processing:</b>{" "}
        to be analysed and exported, your video goes to the provider Modal. Its computers are in
        several countries, the USA among them. Your video is there only while they compute. Modal can keep the sound and
        the transcript for up to {MODAL_KEEP_DAYS}&nbsp;days after that, then it deletes them.
      </li>
    </Ul>
    <p className="mt-2">
      Our service providers are companies from the USA. The list is in the{" "}
      <Link href="/privacy" className="underline underline-offset-2">privacy policy</Link>.
    </p>

    <H>How we protect it</H>
    <p>
      Your data is encrypted whenever it is sent and wherever it is stored. We have a data protection agreement with
      every service provider.
    </p>
    <p className="mt-2">
      If an authority outside the EU demands data from us, we only hand it over if EU or German law allows it.
    </p>

    <H>In which formats you get it</H>
    <p className="mb-2">These you download yourself once you have exported:</p>
    <Ul>
      <li>
        <b>Finished videos and bonus clips:</b> MP4
      </li>
      <li>
        <b>Text for your post:</b> as text to copy
      </li>
    </Ul>
    <p className="mt-4 mb-2">
      These we send you free of charge if you write to <Mail address={OPERATOR.email} />:
    </p>
    <Ul>
      <li>
        <b>Recordings:</b> as a working copy, MP4, 1080p at most, in the format of your project. We delete the file you
        uploaded once it is analysed.
      </li>
      <li>
        <b>Captions of your finished videos:</b> SRT and VTT
      </li>
      <li>
        <b>Project data:</b> JSON. It has the transcript (every word with its time in seconds), your cuts and effects,
        the style of your captions and the text for your post.
      </li>
    </Ul>

    <H>Deleting everything</H>
    <p>
      You can delete your account yourself at any time: in the settings, under “Your data”. All projects and videos are
      gone then, too, and your plan ends at once. Download what you want to keep first. What we still keep for a while after
      that, such as your contract as proof, is in the{" "}
      <Link href="/privacy" className="underline underline-offset-2">privacy policy</Link> under “Storage period”.
    </p>
  </>
);

export function DataText() {
  return <LegalPage doc="data" de={German} en={English} />;
}
