# CleoCuts Betrieb: Überwachung & Alarme

**Erste Linie: ein externer Monitor.** Ein Uptime-Dienst außerhalb von
GitHub (UptimeRobot im Gratis-Tarif, alternativ Better Stack) ruft alle
5 Minuten drei öffentliche URLs auf und schickt bei einem Fehler sofort
eine E-Mail und eine Push-Nachricht aufs Handy:

| Monitor | URL | Art | Alarm, wenn … |
|---|---|---|---|
| API bereit | `https://api.cleocuts.com/ready` | HTTP(s) | kein 2xx: Backend oder Datenbank weg (siehe „API not ready“) |
| Website | `https://cleocuts.com/` | HTTP(s) | kein 2xx (siehe „Web app down“) |
| API-Status | `https://api.cleocuts.com/status` | Keyword, `ALL_OK` muss vorkommen | `ALL_OK` fehlt: die Antwort ist `{"status":"ALERT","alerts":[…]}` mit Codes (was tun: **„/status-Codes“** unten), oder es kommt keine Antwort |

`GET /status` braucht kein Login, antwortet immer mit 200 und nennt nur
Codes, keine Zahlen, IDs oder Namen. Die Prüfungen dahinter laufen
höchstens einmal pro Minute, die API-Keys höchstens einmal pro Stunde.

Einrichten (einmalig, ca. 10 Min, UptimeRobot):

1. uptimerobot.com → Konto anlegen → **Alert Contacts**: deine E-Mail;
   die UptimeRobot-App aufs Handy (Push).
2. **New Monitor → HTTP(s)**: `https://api.cleocuts.com/ready`,
   Intervall 5 Min. Dasselbe für `https://cleocuts.com/`.
3. **New Monitor → Keyword**: `https://api.cleocuts.com/status`,
   Keyword `ALL_OK`, „Alert when keyword **not exists**“, Intervall 5 Min.
4. Test: im Keyword-Monitor kurz `ALL_OK_TEST` eintragen → nach
   spätestens 5 Min kommt der Alarm; wieder `ALL_OK` eintragen.

An UptimeRobot gehen nur diese drei öffentlichen URLs, keine
Nutzerdaten.

**Zweite Linie: vier GitHub-Actions-Workflows.** Sie kosten praktisch
nichts (GitHub Actions ist für öffentliche Repos gratis) und prüfen, was
der externe Monitor nicht sieht (kann Modal noch rendern?). Wenn etwas
kaputt ist, **schlägt der Workflow fehl und GitHub schickt dir eine
E-Mail**. Aber GitHub startet geplante Runs nur nach Kräften:
beobachtet wurden **2 bis 4 Läufe pro Tag** statt alle 10 Min bzw. 6 h,
mit Lücken bis 12 h (Uptime) und 16 h (Ops watch); ausgelassene Termine
holt GitHub nicht nach. Ein Ausfall fällt über GitHub also oft erst
Stunden später auf. Darum ist der externe Monitor die erste Linie.

Die Logs sind öffentlich (das Repo ist public). Die Checks schreiben
deshalb nur Statuscodes, Latenzen und OK/Fehler ins Log, nie
Dollarbeträge, Job-IDs oder Secrets. Aus demselben Grund ist die
Kostenschwelle ein **Secret**: GitHub schreibt jede Umgebungsvariable
eines Schritts im Klartext ins Log, maskiert werden nur Secrets.

| Workflow | Wann | Prüft | Rot, wenn … |
|---|---|---|---|
| **Uptime** (`.github/workflows/uptime.yml`) | geplant alle 10 Min, tatsächlich 2–4-mal am Tag | `GET https://api.cleocuts.com/ready` (Backend **und** Datenbank) und die Startseite `https://cleocuts.com/` | eine der beiden URLs zweimal im Abstand von 30 s keinen 2xx liefert (Timeout 20 s pro Versuch) |
| **Ops watch** → Job *Modal can render* (`.github/workflows/ops-watch.yml`, `.github/scripts/modal_probe.py`) | geplant alle 6 h (00:17, 06:17, 12:17, 18:17 UTC), tatsächlich etwa 2-mal am Tag | ob Modal einen Render-Aufruf überhaupt noch ausführt | Spend-Limit erreicht, Token ungültig, App nicht deployt, keine Antwort in 180 s |
| **Ops watch** → Job *Spend in the last 24 h* (`.github/scripts/cost_guard.py`) | wie *Modal can render* | Verarbeitungskosten der letzten 24 h laut `/admin/costs` | Summe > `CLEO_SPEND_ALERT_USD_PER_DAY` von Railway (Standard **10 USD**; ein Repo-Secret `COST_ALERT_USD_PER_DAY` geht vor), oder der Check kann nicht laufen |
| **Ops watch** → Job *What the server reports* | wie *Modal can render* | `GET https://api.cleocuts.com/status` | die Antwort nennt Codes (was tun: „/status-Codes“ unten) oder kommt nicht. Zweite Linie zum Keyword-Monitor oben |
| **Deploy Modal render**, *diagnose* angehakt (`.github/workflows/modal-deploy.yml`) | nur manuell | App-Status, Fehlerzeilen aus den Modal-Logs (Job-IDs darin als `<id>` maskiert), dann derselbe Probe wie oben | Probe schlägt fehl |
| **Package watch** (`.github/workflows/package-watch.yml`, `.github/scripts/known_holes.py`) | einmal pro Woche (Montag früh) | ob ein Paket, das wir ausliefern (Server, Modal, Website), eine bekannte Sicherheitslücke hat | eine Lücke noch nicht in `.github/known-holes.toml` erklärt ist, oder eine der beiden Datenbanken (OSV, npm) nicht antwortet |

Alle vier kannst du jederzeit von Hand starten: **Actions → Workflow
wählen → Run workflow**.

## Wie funktionieren die Checks?

**Uptime** ruft `/ready` auf. Das antwortet nur mit 200, wenn die
Job-Datenbank innerhalb von 2 s antwortet. `/health` (reine
Lebendigkeit) wird nur bei einem Fehler zusätzlich abgefragt, damit du
im Log siehst, ob das Backend ganz weg ist oder nur die Datenbank
hängt. Die Web-Startseite wird mit Redirects (`-L`) geladen.

**Modal-Probe**: Startet `render_burn_concat` für den Job
`diag-probe`, zu dem es keine Eingabedatei gibt. Funktioniert Modal,
startet ein Container und bricht sofort mit `FileNotFoundError` ab. Das
ist die **gesunde** Antwort. Alles andere ist ein Alarm:

| Ergebnis | Annotation im Run |
|---|---|
| `ResourceExhaustedError` „workspace billing cycle spend limit reached“ | **Modal spend limit reached** |
| anderer `ResourceExhaustedError` (Rate-Limit o. ä.) | Modal refused the call (resource exhausted) |
| `AuthError` / `PermissionDeniedError` | Modal rejected the token |
| `NotFoundError` | Modal app cleocuts-render not found |
| keine Antwort in 180 s / Aufruf abgelaufen | Modal did not run the probe |
| Client hängt komplett (Lookup/Spawn kommt nicht zurück, 270 s Watchdog) | Modal probe hung |
| Netzwerkfehler zu Modal | Could not reach Modal |
| Container stürzt ab oder der Aufruf scheitert in Modal mit einem anderen Fehler (z. B. nach einem kaputten Deploy) | **Modal probe failed** |
| `modal` ist im Runner nicht installiert (Setup-Fehler, nicht Modal) | Modal client missing |
| Secrets fehlen | Modal probe not configured |

Endet der Probe anders als mit der gesunden Antwort (Timeout,
Netzwerkfehler, Watchdog, Abbruch), bricht er seinen Aufruf ab, damit
kein wartender Aufruf später noch einen Container startet.

**Kosten-Check**: Holt `GET /admin/costs` (Header `X-Admin-Token` aus
dem Secret `CLEO_ADMIN_TOKEN`) und vergleicht `spend_last_24h_usd` mit
dem Limit: was die letzten 24 h gekostet haben, **gebucht, wenn es
anfällt**. Jede bezahlte Stufe (Analyse, Render, …) bucht bei ihrem
Ende, was sie gekostet hat (Groq, Claude, Modal, Railway-CPU/RAM),
unabhängig vom Projekt:
- Gelöschte Projekte zählen mit, auch wenn sie mitten in der Arbeit
  gelöscht wurden. Eine Analyse auf Modal, die nicht zurückkommt
  (gelöscht, abgebrochen, hängengeblieben), bucht, was ihr Container
  bis zum letzten Herzschlag (alle 20 s) für Groq/Claude gemeldet hat.
- Test-Jobs (cost-test) zählen mit, es ist echtes Geld.
- Drin ist auch, was Modal seit Oktober 2026 für Daten berechnet, die es
  nach R2 schickt (0,04 USD pro GiB, Teil `usd_egress`) — gerechnet, als
  wäre das freie TiB im Monat schon verbraucht. Bis dahin ist die echte
  Rechnung kleiner.
- Nicht drin sind Speicher und der Egress von Railway (Schätzungen pro
  Job in `usd_all_in`, wenige Cent).
- Gebucht wird seit dem Deploy vom 30.11.2026; Buchungen älter als
  90 Tage werden gelöscht.
- Reichen die Buchungen noch keinen ganzen Tag zurück
  (`spend_ledger_complete` ist `false`: am ersten Tag nach dem Deploy
  oder nach einem Datenbank-Umzug/Restore, die Buchungen ziehen nicht
  mit um), muss zusätzlich `active_last_24h_usd` unter dem Limit
  liegen: `usd_all_in` aller Projekte, die in den letzten 24 h angelegt
  oder geändert wurden.

Antwortet eine API ohne `spend_last_24h_usd` (ein Stand von vor dem
30.11.2026, z. B. nach einem Rollback), summiert der Check stattdessen
`usd_all_in` aller Jobs, die in den letzten 24 h **angelegt oder
geändert** wurden: eine Obergrenze für diese Jobs (ein alter, heute neu
gerenderter Job zählt mit seinen *gesamten* Kosten), gelöschte Jobs
fehlen darin. Die Zeitstempel kommen dann aus `GET /jobs` (mit
Admin-Token: alle Jobs). Ist `GET /jobs` nicht verfügbar (Accounts aus → 404, der
Standard, solange `CLERK_ISSUER` nicht gesetzt ist), nimmt der Check
erst die Gesamtsumme aller Jobs: Liegt sogar die unter dem Limit, ist
alles OK. Sonst holt er `updated_at` der Jobs aus `GET /jobs/status`
(mit ausgeschalteten Accounts ohne Login erreichbar, 50 Jobs pro
Request; `updated_at` wird beim Anlegen und bei jeder Änderung gesetzt).
Nur wenn auch das nicht antwortet, meldet er „Cost guard could not
run“, statt zu raten.

## Wie Alarme ankommen

GitHub schickt bei jedem **fehlgeschlagenen** Run eine E-Mail:

- **Geplante Runs** (die `schedule`-Trigger): an die Person, die die
  `cron`-Zeile im Workflow zuletzt geändert hat. Wurde der Workflow
  deaktiviert und wieder aktiviert, geht die Mail an die Person, die ihn
  **wieder aktiviert** hat.
- **Manuelle Runs**: an die Person, die sie gestartet hat.

### Einmalig nach dem Merge einrichten (wichtig)

Die Workflow-Dateien werden nicht von deinem GitHub-Account angelegt.
Damit die Mails sicher **bei dir** landen:

1. **Actions → Uptime → „···“ (oben rechts) → Disable workflow**, dann
   **Enable workflow**. Ab jetzt bist du der Empfänger.
2. Dasselbe für **Actions → Ops watch** und **Actions → Package watch**.
3. **GitHub → Settings → Notifications** (github.com/settings/notifications)
   → Abschnitt **System → Actions**: „Email“ einschalten und
   **„Only notify for failed workflows“** anhaken. Optional „GitHub
   Mobile“ für Push aufs Handy.
4. Prüfen, dass die Mail-Adresse unter **Settings → Notifications →
   Default notifications email** eine ist, die du liest.

### Alarm-Test (2 Minuten)

1. **Settings → Secrets and variables → Actions → Variables → New
   repository variable**: `CLEO_WEB_URL` = `https://cleocuts.com/gibt-es-nicht`
2. **Actions → Uptime → Run workflow**. Nach ca. 1 Min ist der Run rot
   und die Mail kommt.
3. Variable `CLEO_WEB_URL` **sofort wieder löschen**, sonst schlägt
   auch jeder geplante Run fehl.

### Gut zu wissen

- Während eines Ausfalls kommt **bei jedem fehlgeschlagenen
  Uptime-Run eine Mail**, in der Praxis also nur ein paar am Tag. Bei
  einem bekannten, längeren Ausfall: Workflow deaktivieren und danach
  wieder aktivieren (macht dich nebenbei wieder zum Empfänger).
- GitHub führt geplante Runs **nur nach Kräften** aus: im November 2026
  liefen von 144 geplanten Uptime-Runs pro Tag 2 bis 4, Ops watch lief
  etwa 2-mal statt 4-mal am Tag (Lücken bis 12 h bzw. 16 h, nichts wird
  nachgeholt). Die Workflows sind die zweite Linie, kein SLA-Monitor:
  schnell melden muss der externe Monitor (oben).
- In öffentlichen Repos **deaktiviert GitHub geplante Workflows nach
  60 Tagen ohne Aktivität im Repo** (vorher kommt eine Warn-Mail).
  Dann unter Actions wieder aktivieren.
- Andere URLs, z. B. für Staging: Repo-Variablen `CLEO_API_URL` und
  `CLEO_WEB_URL` (gelten für Uptime; `CLEO_API_URL` auch für den
  Kosten-Check).

## /status-Codes: was tun?

Meldet der Keyword-Monitor einen Alarm, zeigt
`curl -s https://api.cleocuts.com/status` die Codes (öffentlich, kein
Token nötig). Mehrere Codes gleichzeitig sind möglich. Ein Code
verschwindet von selbst, sobald die Ursache weg ist (spätestens eine
Minute danach, die Keys eine Stunde danach oder sofort nach einem
Redeploy).

| Code | Bedeutung | Tun |
|---|---|---|
| `spend_high` | Die Verarbeitung der letzten 24 h hat mindestens `CLEO_SPEND_ALERT_USD_PER_DAY` gekostet (Railway-Variable, Standard **10 USD**; Kosten-Tests nicht mitgezählt). Mit `CLEO_COST_GUARD=on`: die Provider-Kosten (Groq, Claude, Modal; deine eigenen mitgezählt, die Railway-Schätzung nicht) — dann die Variable auf **50** | wie „Spend above COST_ALERT_USD_PER_DAY“ unten: `/admin/costs` **lokal** ansehen. Erwartetes Wachstum: Variable anheben (dann neu deployen) |
| `spend_cap` | Der Tagesdeckel ist erreicht (siehe **„Tagesdeckel für Ausgaben“** unten): neue Uploads bekommen 503 `beta_full_today` („Die Beta ist gerade voll“, und ab wann es wieder geht), ab dem doppelten Deckel auch neue Exporte. Was schon läuft, läuft zu Ende. Mit `CLEO_COST_GUARD=on` heißt der Code: die **Notbremse** hat ausgelöst (siehe „Geschlossene Beta (Phase 2)“ unten) | `/admin/costs` lokal ansehen: Missbrauch (ein Absender, viele Uploads) oder echtes Wachstum? Der Deckel löst sich von selbst, sobald die Ausgaben der letzten 24 h darunter fallen. Ist er zu knapp: `CLEO_SPEND_CAP_USD_PER_DAY` auf Railway anheben und neu deployen (`0` schaltet ihn aus, nur im Notfall) |
| `analyses_failing` | In den letzten 24 h sind mindestens 3 Analysen aus **unseren** Gründen gescheitert, und das sind mehr als 20 % der beendeten (nicht mitgezählt: Kosten-Tests und Dateien, die nichts taugen: `no_audio`, `no_video`, `no_speech`, `unreadable_video`, `picture_too_large`, zu kurz/zu lang; scheitert ffmpeg aus **unseren** Gründen, heißt das auch `unreadable_video` und zählt mit) | **Ops inspect** starten: „analyses and renders“ zeigt die Fehlercodes. `analyze_unavailable` / `modal_failed` → Modal (siehe die Modal-Alarme unten, `modal app logs cleocuts-render` **lokal**), `transcription_unavailable` → unsere eigene Spracherkennung **und** Groq (mit `CLEO_EARS=groq`: nur Groq), `processing_interrupted` → Neustarts / `→ dead` im Railway-Log. Kam es nach einem Deploy: den letzten guten Stand wieder deployen |
| `breaker_open` | Ein Dienst nimmt nichts an: unsere eigene Spracherkennung fällt aus und Groq lehnt ab (mit `CLEO_EARS=groq`: Groq lehnt ab), bei Anthropic ist das Ausgabenlimit erreicht oder das Guthaben leer, oder Modal ist weg (ein offener Breaker der Warteschlange, seit 10 min nur Absagen, oder nach einem Ausfall bekommt niemand eine Antwort). Alles wartet und läuft von selbst weiter: Analysen bis zu 2 h auf Groq und Modal (danach Fehler + Erstattung) und 30 min auf Anthropic (danach ohne LLM-Schritte), Exporte bis zu 30 min auf Modal (danach zurück in den Editor). Renders laufen ohne Hooks/Post-Text, solange Anthropic fehlt | **Vor Ablauf dieser Zeit beheben, dann geht kein Video verloren.** **Ops inspect** → „task queue now“ zeigt, welcher (`open`, `refusing` oder `half_open`); dann die passende Zeile unter „Task-Warteschlange“ unten (Groq-Kontingent, Anthropic Console → Billing und Limits, Modal → „Modal spend limit reached“) |
| `backup_stale` | Nur mit Postgres: seit 36 h kein nächtlicher Dump in R2 (oder noch nie, oder R2 fehlt) | Railway-Log nach `[backup] Postgres backup FAILED` durchsuchen (ERROR, nennt den Grund); in der Railway-Shell `python -m backend.pg_backup run`; R2-Zugang/Bucket prüfen (DEPLOY.md 8.4) |
| `cleanup_failing` | Das stündliche Aufräumen ist als Ganzes gescheitert: Projekte, deren Zeit um ist, werden gerade **nicht** gelöscht (anders, als die Datenschutzseite es sagt). Es versucht es jede Stunde wieder; sobald ein Lauf klappt, ist die Warnung weg | Railway-Log nach `[retention] sweep failed` durchsuchen (ERROR, nennt den Grund, meist die Datenbank). Bleibt es mehrere Stunden: Railway → Postgres ansehen (läuft sie, ist das Volume voll?) |
| `anthropic_key` | `ANTHROPIC_API_KEY` fehlt auf Railway oder Anthropic lehnt ihn ab (401/403): **jeder Export kommt ohne Post-Text und Hashtags**, keine Bonus-Clips | Anthropic Console → API Keys → neuen Key anlegen, auf Railway eintragen, neu deployen. Denselben Key im Modal-Secret `cleocuts-ai` erneuern (die Analyse auf Modal nutzt ihn für die Text-Bereinigung; dieser Check sieht das Secret nicht) |
| `groq_key` | `GROQ_API_KEY` fehlt auf Railway oder Groq lehnt ihn ab: die Nachtranskription im Editor und Analysen auf Railway (Rückfall, wenn Modal fehlt) scheitern. Schreibt unsere eigene Spracherkennung auf (DEPLOY.md 11.6), ist Groq nur die Reserve: ein abgelehnter Key wird trotzdem gemeldet, ein fehlender nur, solange Groq einspringen muss | Groq-Konsole → neuen Key, auf Railway und im Modal-Secret `cleocuts-ai` eintragen, neu deployen |
| `groq_low` | Von den Anfragen, die Groq unserem Konto in 24 h erlaubt, sind weniger als 30 % übrig (Gratis-Tarif: 100 am Tag, ein kurzes Video braucht 1 bis 2; alle 14 Minuten kommt eine zurück). Der Stand kommt aus Groqs eigener Antwort bei jeder Analyse. Kommt nur, solange Groq für unsere eigene Spracherkennung einspringen muss, oder mit `CLEO_EARS=groq` | `ears_failed` beheben; steht `CLEO_EARS` auf `groq`: die Variable löschen (DEPLOY.md 11.6). Einen bezahlten Tarif verkauft Groq zur Zeit nicht. Sind alle weg, warten neue Analysen bis zu 2 h (`breaker_open`), dann Abbruch und Minuten zurück. Die untere Hälfte gehört den Analysen allein: Ist mehr als die Hälfte verbraucht, transkribiert der Editor zurückgeholte Stellen erst wieder nach, wenn genug da ist: An der Stelle steht, dass es gerade keinen Text gibt, und der Editor versucht es später von selbst noch einmal, solange das Projekt offen ist. Eine Freigabe, mit allen ihren Konten, darf das ohnehin höchstens 200-mal am Tag |
| `ears_failed` | Unsere eigene Spracherkennung (DEPLOY.md 11.6) hat in den letzten 6 Stunden mindestens einmal nicht geantwortet, und Groq ist eingesprungen. Niemand hat etwas gemerkt, aber Groq erlaubt nur 100 Anfragen am Tag | Einmal kann vorkommen, die Warnung geht nach 6 Stunden von selbst weg. Kommt sie wieder: den Grund nennt die Zeile `[ears] ours failed: …` (`modal app logs cleocuts-render` **lokal**, beim Editor im Railway-Log). `NotFoundError` → die App fehlt: Actions → „Deploy Modal render“. `TimeoutError` → Modal hatte keine Grafikkarte frei oder war zu langsam: status.modal.com. Anderes → `modal app logs cleocuts-ears` **lokal**. Dauert es: auf Railway `CLEO_EARS` = `groq` setzen, dann macht es Groq (DEPLOY.md 11.6) |
| `modal_half` / `modal_high` | Vom Monatslimit bei Modal ist nach unserer eigenen Rechnung mindestens die Hälfte verbraucht, und mehr als vom Monat schon vorbei ist / sind mindestens 80 % verbraucht (`CLEO_MODAL_LIMIT_USD`, Standard **42,50 USD**). Ist es voll, stoppt Modal alles: keine Analyse und kein Export mehr, für niemanden | das Limit erhöhen, bevor es voll ist: **„Modals Monatslimit“** unten. Die Warnung geht weg, sobald die neue Zahl auf Railway steht, spätestens am Monatsersten |
| `access_config` | Die Zugangs-Schalter der geschlossenen Beta passen so nicht zusammen — meist kommt **niemand** an die Verarbeitung (auch du nicht). Den Grund nennt das Dashboard (Warnung `access_config` mit Detail) und die Startzeile im Railway-Log `[access] WARNING: access_config <detail>`: `identity_unavailable` (Gate oder Owner-Liste an, aber `CLERK_SECRET_KEY` fehlt: keine Adresse kann bestätigt werden), `identity_refused` (Clerk weist die Anfragen des Servers ab, meist ein falscher oder zurückgezogener `CLERK_SECRET_KEY`: wer noch nicht bekannt ist, kommt nicht rein, auch du nicht; der Server prüft den Schlüssel beim Start und dann stündlich, also auch bevor sich jemand anmeldet: Railway-Log `[keys] CLERK_SECRET_KEY REJECTED by clerk (401/403)`, bei einer Anmeldung `[identity] Clerk user lookup failed: HTTP 401` oder `403`; „Ops inspect“ zeigt den Stand unter „provider keys“ als `clerk`), `auth_off` (Gate `on`, aber `CLERK_ISSUER` fehlt: alle bekommen 401), `gate_invalid` (Tippfehler in `CLEO_ACCESS_GATE`, gilt als `on`), `owner_invalid` (ein Eintrag in `CLEO_OWNER_EMAILS` ist keine Adresse), `claim_until_invalid` (`CLEO_ANON_CLAIM_UNTIL` unlesbar: Übernehmen alter Projekte gesperrt) | die genannte Variable auf Railway richtigstellen und neu deployen; eilt es, `CLEO_ACCESS_GATE=shadow` (niemand wird abgewiesen) und dann in Ruhe suchen. Siehe **„Geschlossene Beta (Phase 2): was tun?“** unten |
| `status_error` | Eine Prüfung konnte nicht laufen (meist die Datenbank) | `/ready` ansehen (Monitor „API bereit“); Railway-Log nach `[status]` durchsuchen (nennt die Prüfung und die Fehlerklasse) |

Die Key-Zustände zeigt auch **Ops inspect** („provider keys“: ok,
MISSING, REJECTED, oder „check failed“, wenn die Prüfung selbst nicht
durchkam — das löst keinen Alarm aus).

## Tagesdeckel für Ausgaben

Die offene Beta ist anonym. Damit niemand (auch kein Skript) über Nacht
das Budget verbraucht, rechnet das Backend selbst mit: Jede bezahlte
Stufe bucht bei ihrem Ende, was sie gekostet hat (dieselben Buchungen
wie `spend_last_24h_usd` in `/admin/costs`, ohne Kosten-Tests).
Erreichen die Ausgaben der letzten 24 h `CLEO_SPEND_CAP_USD_PER_DAY`
(Railway-Variable, Standard **25 USD**, `0` = aus):

- **neue Uploads** (multipart init, presign, `POST /jobs`) bekommen 503
  `beta_full_today` mit `Retry-After: 3600`; die Web-App sagt dazu, dass
  die Beta gerade voll ist und ab wann es wieder geht (`resets_at`). Der
  Deckel zählt die letzten 24 Stunden, nicht den Tag: Um Mitternacht wird
  nichts frei, sondern sobald genug Buchungen einen Tag alt sind.
- **neue Exporte** erst ab dem **doppelten** Deckel: wer schon ein
  analysiertes Projekt hat, kann es noch fertigstellen. Spekulative
  Renders (nur mit `CLEO_SPECULATIVE_RENDER`) starten schon ab dem
  einfachen Deckel nicht mehr.
- **Laufende** Analysen und Renders werden nie abgebrochen.
- Jeder API-Prozess liest die Summe höchstens einmal pro Minute. Kippt
  der Zustand, steht genau eine ERROR-Zeile im Railway-Log
  (`[spend] DAILY SPEND CAP REACHED …`, `TWICE THE DAILY SPEND CAP …`
  bzw. `spend under the daily cap again …`, nur Zahlen), und `/status`
  meldet `spend_cap`.
- Auch Kosten-Tests werden dann abgewiesen (ihre eigenen Ausgaben zählen
  nicht mit; als Kosten-Test markieren darf einen Job nur, wer das
  Admin-Token mitschickt).

Bewusst **kein** Limit pro Adresse für anonyme Besucher (gleichzeitig
laufende Jobs pro IP): Mobilfunkanbieter legen viele Kunden hinter
dieselbe öffentliche Adresse, ein solches Limit würde Fremde gemeinsam
aussperren. Gegen eine einzelne Adresse, die die Warteschlange füllt,
wirken stattdessen: `CLEO_UPLOAD_INITS_PER_HOUR` (Standard **20**
Upload-Starts pro Stunde und Besucher; multipart init, presign und
`POST /jobs` mit Datei zählen, Uploads mit dem Admin-Token nicht),
die globale Warteschlange
(`CLEO_MAX_QUEUE`) und dieser Tagesdeckel. `CLEO_MAX_ACTIVE_PER_USER`
gilt nur für **angemeldete** Nutzer (Ops inspect schreibt „signed-in
only“ dahinter); solange Accounts aus sind, für niemanden. Nur die
Anfragen selbst haben eine Grenze je Adresse, weit über dem, was ein
Büro braucht: 3000 in der Minute (DEPLOY.md 9.5).

Die harte Grenze bleiben die Ausgabenlimits bei Modal, Anthropic und
Groq selbst: in den Konsolen gesetzt lassen.

## Was tun bei welchem Workflow-Alarm?

Den Titel des Alarms siehst du im fehlgeschlagenen Run ganz oben unter
„Annotations“.

### Modals Monatslimit

Analysen, Exporte und die Spracherkennung laufen über ein einziges Konto
bei Modal, und das hat ein Limit im Monat. Modal verrät einem Programm den
Verbrauch erst ab dem Team-Tarif, das Limit nie. Deshalb rechnen wir selbst
mit: Dashboard → Kosten → „Dieser Monat bei Modal“. Ab 80 % warnt es laut
(`modal_high`). Ab der Hälfte warnt es (`modal_half`), solange vom Limit mehr
verbraucht ist als vom Monat vorbei: Die Hälfte am 10. ist eine Warnung, am
26. ist sie in Ordnung.

**So erhöhst du es:**

1. **modal.com/settings/usage** öffnen. Dort stehen zwei Zahlen: „Workspace
   budget“ (alles, was wir verbrauchen, Guthaben mitgezählt) und „Spend
   limit“ (was du davon bezahlst). Beide erhöhen, am besten auf das
   Dreifache eines erwarteten Monats.
2. Railway → Backend-Service → Variables → `CLEO_MODAL_LIMIT_USD` = das neue
   „Workspace budget“, nur die Zahl (`150`, mit Punkt statt Komma) → Deploy.
3. Bietet Modal keine höhere Zahl an: Sie wächst mit jeder bezahlten
   Rechnung. Eilt es, an billing@modal.com schreiben.

**Unsere Zahl ist eine Schätzung.** Es gilt immer die auf Modals Seite.

- Meist liegen wir darüber: Wir zählen die Daten, die Modal verlassen, vom
  ersten GB an. Das erste TiB im Monat ist aber frei, das sind bis zu 41 USD
  Unterschied. Steht bei Modal dauerhaft viel weniger als bei uns, darf
  `CLEO_MODAL_LIMIT_USD` um den Unterschied höher sein als das echte Limit.
- Nicht dabei ist, was ein Container nach seiner Arbeit noch wartet (bei
  einem Export höchstens eine Minute, unter 1 Cent), und was Modal beim
  Deployen baut. Dazu alles, was jemand direkt bei Modal startet.
- Gezählt wird der Kalendermonat in UTC, mit deinen eigenen Videos, den
  Kosten-Tests und allem, was gelöscht ist. Buchungen von vor dem
  Dezember-Update, das den Anteil von Modal notiert, zählen ganz, also mit
  Groq und Claude: Bis zum 1. Januar 2027 steht deshalb etwas zu viel da.

### Modal spend limit reached

Modal nimmt nichts mehr an, bis das Limit erhöht ist (genau das hat am
28.09.2026 die Produktion lahmgelegt). Mit der Warteschlange warten
Exporte bis zu 30 Minuten und Analysen (die auf Modal laufen) bis zu
2 Stunden und laufen dann von selbst weiter, höchstens ein paar Minuten
nach dem Erhöhen.

1. Das Limit erhöhen, wie unter **„Modals Monatslimit“** oben.
2. **Actions → Ops watch → Run workflow**. Der Job *Modal can render*
   muss grün werden.
3. Danach schauen, *warum* das Limit erreicht war: Modal Dashboard →
   Usage (welche App, welcher Tag) und `/admin/costs` (siehe
   „Spend above COST_ALERT_USD_PER_DAY“). Hat es länger gedauert: die
   Exporte sind zurück im Editor und müssen neu gestartet werden, die
   Analysen stehen auf Fehler, ihre Minuten sind erstattet.

### Modal refused the call (resource exhausted)

Meist ebenfalls das Spend-Limit, sonst ein Rate-Limit. Erst Settings →
Usage prüfen, dann in ein paar Minuten den Workflow erneut starten.

### Modal rejected the token

Token widerrufen oder abgelaufen. **Modal Dashboard → Settings → API
Tokens** → neues Token anlegen und `MODAL_TOKEN_ID` /
`MODAL_TOKEN_SECRET` an **beiden** Stellen ersetzen: GitHub (Settings →
Secrets and variables → Actions) **und** Railway (Backend-Service →
Variables, danach neu deployen).

### Modal app cleocuts-render not found

Die Render-App ist nicht deployt (oder wurde gestoppt). **Actions →
Deploy Modal render → Run workflow** (diagnose *nicht* anhaken) oder
lokal `modal deploy backend/modal_render.py`.

### Modal did not run the probe / Modal probe hung / Could not reach Modal

1. status.modal.com prüfen.
2. Modal Dashboard → Apps → `cleocuts-render`: hängende Aufrufe,
   abstürzende Container? Und Settings → Usage (Spend-Limit).
3. **Actions → Deploy Modal render → Run workflow mit diagnose
   angehakt**: Das zeigt App-Status und die letzten Fehlerzeilen (Job-IDs
   darin als `<id>` maskiert; ungekürzt nur lokal:
   `modal app logs cleocuts-render`).
4. Ein einzelner Netzwerkfehler kann Zufall sein. Run wiederholen.

### Modal probe failed

Modal hat den Aufruf angenommen und einen Container gestartet, aber der
ist abgestürzt oder der Aufruf ist mit einem unerwarteten Fehler
gescheitert (der Fehlertext steht in Klammern hinter der Annotation).
Meist ein kaputter Deploy der Render-App, z. B. ein fehlendes Paket im
Image oder eine geänderte Signatur von `render_burn_concat`. Renders
schlagen dann ebenfalls fehl.

1. **Actions → Deploy Modal render → Run workflow mit diagnose
   angehakt**: Die Fehlerzeilen aus den Modal-Logs zeigen, woran der
   Container scheitert. Modal Dashboard → Apps → `cleocuts-render`
   zeigt dasselbe.
2. Kam der Alarm nach einem Deploy: den letzten funktionierenden Stand
   wieder deployen. Entweder den kaputten Commit auf `main` per
   `git revert` rückgängig machen (der Push deployt automatisch) oder
   lokal den guten Commit auschecken und `modal deploy
   backend/modal_render.py`.
3. **Actions → Ops watch → Run workflow**. Der Job *Modal can render*
   muss grün werden.
4. Kein Deploy vorher: status.modal.com prüfen und den Run wiederholen.

### Modal client missing

Nur ein Setup-Fehler im Workflow: `pip install modal` ist im Runner
fehlgeschlagen oder fehlt. Modal selbst ist nicht betroffen. Den
fehlgeschlagenen Schritt *Install the Modal client* im Log ansehen und
den Run wiederholen.

### API not ready

Im Log steht direkt darunter `/health`:
- **`/health` = 200, `/ready` nicht**: Das Backend läuft, aber die
  **Datenbank** antwortet nicht (Postgres/Volume auf Railway).
  `curl -s https://api.cleocuts.com/ready` zeigt `db_timeout` oder
  `db_error`. Railway → Datenbank-Service: läuft er, ist der Speicher
  voll? Siehe DEPLOY.md §8.
- **beides down**: Das Backend ist weg. Railway → Backend-Service →
  Deployments/Logs: abgestürzt, Deploy fehlgeschlagen,
  Speicher/Volume voll? Notfalls den letzten funktionierenden Deploy
  erneut ausrollen (Redeploy). Railway-Status: status.railway.com.

### Web app down

Railway ist hier nicht beteiligt. **Vercel → Projekt → Deployments**:
Ist der letzte Deploy kaputt, den vorherigen per **Instant Rollback /
Promote to Production** zurückholen. Sonst DNS/Domain in Cloudflare und
vercel-status.com prüfen.

### Spend above COST_ALERT_USD_PER_DAY

Die Verarbeitung der letzten 24 h hat mehr gekostet als das Limit
(siehe „Kosten-Check“ oben). Die Zahlen stehen absichtlich **nicht** im
öffentlichen Log. Schau sie dir **lokal** an (nie in einem Workflow):

```bash
export CLEO_ADMIN_TOKEN=…   # derselbe Wert wie auf Railway
curl -s -H "X-Admin-Token: $CLEO_ADMIN_TOKEN" \
  https://api.cleocuts.com/admin/costs | python3 -m json.tool | less
```

`spend_last_24h_usd` ist die Zahl, die der Check vergleicht. Die
`rows` (nur noch vorhandene Projekte) sind nach `usd_all_in` absteigend
sortiert. `owner_id` zeigt, ob ein einzelner Account (Missbrauch?
Endlosschleife?) dahintersteckt, `usd` die Aufteilung (Modal, Daten von
Modal nach R2 = `usd_egress`, eigene Spracherkennung = `usd_ears`, Groq,
Claude, Speicher). Ist
`spend_last_24h_usd` hoch, die `rows` aber nicht: Die teuren Projekte
wurden schon gelöscht.
- Missbrauch oder Fehler: Nutzer sperren bzw. Bug fixen. Ab
  `CLEO_SPEND_CAP_USD_PER_DAY` nimmt das Backend selbst keine neuen
  Uploads mehr an („Tagesdeckel für Ausgaben“ oben); die harte
  Kostengrenze für Modal bleibt das Modal-Spend-Limit.
- Erwartetes Wachstum: `CLEO_SPEND_ALERT_USD_PER_DAY` auf Railway
  anheben, z. B. `50`: die Schwelle gilt für `/status` und für diesen
  Check. Steht im Repo ein Secret `COST_ALERT_USD_PER_DAY`, gilt hier
  dessen Zahl: löschen oder mit anheben (**Settings → Secrets and
  variables → Actions**). **Keine Repo-Variable** nehmen: deren Wert
  stünde bei jedem Run im öffentlichen Log.

### Cost guard could not run

Der Text der Annotation sagt, was fehlt:
- **401**: Das GitHub-Secret `CLEO_ADMIN_TOKEN` stimmt nicht mit dem auf
  Railway überein. Beide auf denselben Wert setzen.
- **404** auf `/admin/costs`: `CLEO_ADMIN_TOKEN` ist auf Railway nicht
  gesetzt (dann ist der Endpoint aus).
- **failed twice (HTTP 5xx / Netzwerk)**: API down, siehe Uptime-Alarm.
- **Can't tell the last 24 h apart**: Nur mit einer API ohne
  `spend_last_24h_usd` (siehe „Kosten-Check“ oben): Weder `GET /jobs`
  noch `GET /jobs/status` hat geantwortet. Meist ist die API gerade
  gestört; sonst den aktuellen Stand deployen.
- **not configured / misconfigured**: Secret `CLEO_ADMIN_TOKEN` fehlt,
  oder das Secret `COST_ALERT_USD_PER_DAY` ist keine positive Zahl.

### Known hole in a package

Ein Paket, das wir ausliefern, hat eine bekannte Lücke, die noch niemand
angesehen hat. Name und Nummer stehen in der Meldung, die Beschreibung
unter `https://osv.dev/<Nummer>`. Am einfachsten gibst du die Meldung
Claude. Betrifft uns die Lücke: Paket anheben („Pakete anheben“ unten) und
ausliefern. Betrifft sie uns nicht: mit Grund in
`.github/known-holes.toml` eintragen. **Package watch could not run**: nur
eine Störung, den Run wiederholen.

## Uploads abgelehnt? ("Ops inspect")

Jede Ablehnung der Upload-Routen (multipart init / sign / complete,
presign, POST /jobs) wird als `upload_refused`-Event gespeichert: Code,
Größe, Länge, freier Platz, Reservierungen, laufende Uploads/Analysen —
ohne Nutzerdaten (nur ein Hash). Ansehen: GitHub → Actions → **Ops
inspect (live backend)** → *Run workflow* (liest `GET /admin/capacity`
mit dem Secret `CLEO_ADMIN_TOKEN`; das Log zeigt nur Zahlen und Codes).

| Ausgabe | Bedeutung | Tun |
|---|---|---|
| `DISK: … server_storage_full`, `ROOM: … does not fit` | das Volume (`CLEO_TMP_ROOT`) ist für das Video zu klein | Railway-Volume vergrößern, oder `CLEO_TMP_ROOT` auf die Container-Platte legen (DEPLOY.md 10.6) |
| `RATE: … too_many_uploads` | `CLEO_UPLOAD_INITS_PER_HOUR` erreicht (Standard 20 Upload-Starts pro Stunde und Besucher: multipart init, presign und `POST /jobs` mit Datei) | gehäuft von wenigen Absendern: Missbrauch, nichts tun; sonst Limit anheben |
| `QUEUE: … server_busy` | mehr als `CLEO_MAX_QUEUE` Analysen warten (mit Warteschlange: der Wert unter „limits in effect“, mit Modal standardmäßig 500) | `CLEO_MAX_RUNNING_INGEST` / Queue prüfen |
| `SIGN-IN: … server_busy` | der Anmeldedienst (Clerk) konnte die Adresse eines Kontos nicht bestätigen; die Warteschlange war **nicht** voll | die Zeile `clerk` unter „provider keys“ ansehen. Nicht `ok`: `CLERK_SECRET_KEY` auf Railway prüfen. `ok`: Clerk war kurz weg, nichts tun |
| `BUSY: … server_busy without a cause` | ältere Einträge (bis Ende Dezember 2026): welche der beiden Ursachen es war, steht noch nicht dabei | nichts |
| `SPEND CAP: … beta_full_today` | der Tagesdeckel `CLEO_SPEND_CAP_USD_PER_DAY` ist erreicht — mit `CLEO_COST_GUARD=on` die Notbremse `CLEO_BREAKER_USD_PER_DAY` | siehe „Tagesdeckel für Ausgaben“, „Geschlossene Beta (Phase 2)“ und `/status` `spend_cap` |
| `LEAK?: …` | Upload-Plätze ohne Worker, älter als 10 min | verfallen nach `CLEO_UPLOAD_ENTRY_TTL_S` (2 h) von selbst |
| „ceilings“: `requests: … refused` | so viele Anfragen wurden abgelehnt, weil von ihrer Adresse mehr als `CLEO_MAX_REQUESTS_PER_MIN` kamen (seit dem letzten Neustart des Backends). `went on`: so viele Konten haben an einer solchen Adresse weitergearbeitet, jedes mit seiner eigenen Grenze | 0 ist normal. Sonst nichts tun, dafür ist die Grenze da |
| „ceilings“: `saves: … refused` | ein Konto (oder alle zusammen) hat mehr gespeichert als `CLEO_SAVE_MB_PER_MIN` erlaubt; der Editor speichert es kurz danach | 0 ist normal. Kommt es öfter vor und beschwert sich jemand: Wert anheben |
| „ceilings“: `reads: … refused` | ein Konto hat in einer Minute mehr aus seinen Projekten gelesen als `CLEO_READ_MB_PER_MIN` erlaubt; die App wartet und fragt von selbst noch einmal | 0 ist normal. Kommt es öfter vor und beschwert sich jemand: Wert anheben. Sonst nichts tun |
| „the visitor's address“: `fine: …` | Railway trägt die echte Adresse des Besuchers ein. Dafür schickt der Check eine erfundene mit und sieht nach, welche beim Backend ankommt | nichts |
| `ADDRESS: …` | die Adresse, die das Backend sieht, ist nicht die, die Railway eintragen soll | melden: das Backend muss sie dann anders lesen (`visitor` in `backend/limits.py`, `_client_ip` in `backend/main.py`) |

Mit der geschlossenen Beta stehen in den Ablehnungen auch `no_access`
(angemeldet ohne Freigabe), `quota_exceeded` (Minuten leer) und
`usage_limit` (Kostenbremse des Kontos) — gewollte Antworten, kein
Defekt; wer betroffen ist, zeigt das Dashboard (siehe unten).

Eine Analyse, während der das Volume unter `CLEO_MIN_FREE_GB` fällt,
bricht ab (ihr ffmpeg wird beendet) und endet als `server_storage_full`
mit Rückerstattung — im Log `disk guard: … under the … GB floor`.

## Geschlossene Beta (Phase 2): was tun?

Schalter, Reihenfolge und Rollback: DEPLOY.md 7.5–7.8. Hier das
Tagesgeschäft. Dein Werkzeug ist das Dashboard (`/app/admin`, nur für
dich; der Weg dorthin: Einstellungen → „Admin“, ganz oben): Warnungen,
Beta-Liste, Kosten, Videos, Nutzer und später der Umsatz. Es lädt jede
Minute neu, solange es offen ist. Seine Warnungen stehen dort in Worten
und sagen, was zu tun ist; die Codes in diesem Dokument heißen dort:

| Code | im Dashboard |
|---|---|
| `access_config` | „Die Einstellungen für den Zugang passen nicht“ |
| `user_near_limit`, `user_at_limit` | „1 Konto über der Hälfte seines Kostenlimits“, „1 Konto hat sein Kostenlimit erreicht“ |
| `spend_cap` | „Die Notbremse ist gezogen“ (mit `CLEO_COST_GUARD=on`), sonst „Das Tageslimit für Kosten ist erreicht“ |
| `shadow_refusals` | „Im Probelauf …-mal abgelehnt“ |
| `identity_lookup_failing` | „Clerk antwortet nicht“ |
| `guard_off` | „Kein Kostenlimit pro Konto“ |

Notweg ohne Dashboard: dieselben Routen mit dem Admin-Token, **lokal**
im Terminal (nie in einem Workflow — das Log ist öffentlich), Adressen
nur im JSON-Body, nie in der URL:

```bash
export CLEO_ADMIN_TOKEN=…   # derselbe Wert wie auf Railway
A=https://api.cleocuts.com
curl -s -H "X-Admin-Token: $CLEO_ADMIN_TOKEN" $A/admin/overview | python3 -m json.tool | less
curl -s -H "X-Admin-Token: $CLEO_ADMIN_TOKEN" $A/admin/beta | python3 -m json.tool | less
curl -s -H "X-Admin-Token: $CLEO_ADMIN_TOKEN" "$A/admin/users?sort=usd_30d" | python3 -m json.tool | less
curl -s -X POST -H "X-Admin-Token: $CLEO_ADMIN_TOKEN" -H "Content-Type: application/json" \
  -d '{"emails": ["person@example.com"]}' $A/admin/beta          # freigeben
curl -s -X POST -H "X-Admin-Token: $CLEO_ADMIN_TOKEN" -H "Content-Type: application/json" \
  -d '{"emails": ["person@example.com"]}' $A/admin/beta/remove   # entfernen
```

Das Backend schreibt nie Adressen ins Log, in Events oder nach Sentry —
nur Zahlen und Codes. Darum steht dort auch nicht, *wer* betroffen ist:
das zeigt nur das Dashboard.

### „Ich bin freigeschaltet, bekomme aber keinen Zugang“

Die Web-App zeigt dann „Dieses Konto ist nicht in der Beta“ und darunter
die Adresse, mit der die Person angemeldet ist; die API antwortet 403
`no_access`. Der Reihe nach:

1. **Dashboard → Beta-Liste:** steht die Adresse da? *Fehlt* sie:
   hinzufügen. Steht sie unten bei „Entfernt oder abgelaufen“
   (abgelaufen: 12 Monate ab der ersten Anmeldung vorbei): dort
   „Freischalten“ — die nächste Anmeldung startet 12 neue Monate, mit
   derselben Freigabe.
2. **Dashboard → Nutzer:** mit welcher Adresse ist die Person
   angemeldet? Oft eine andere als die freigeschaltete (zweite
   Google-Adresse, Firmen- statt Privatadresse). Dann entweder diese
   Adresse freischalten (Knopf in ihrer Zeile) oder die Person meldet
   sich mit der richtigen neu an („Mit anderer E-Mail anmelden“ auf
   derselben Seite). Groß-/Kleinschreibung ist egal, bei Gmail auch
   Punkte und `+…`. Freischalten gilt, sobald die Person CleoCuts das
   nächste Mal öffnet.
3. **Bestätigt?** Nur eine bestätigte, primäre Adresse zählt; fehlt das,
   steht in ihrer Zeile „E-Mail noch nicht bestätigt“. Dann muss sie den
   Bestätigungslink/-code abschließen (oder neu registrieren); in Clerk
   → Users steht die Adresse solange auf *unverified*.
4. **Gerade erst geändert?** Hat die Person in ihrem Profil die
   freigeschaltete Adresse zur Hauptadresse gemacht, gilt sie nach
   spätestens einer Minute, und die Seite geht von selbst auf. (Das
   Backend schlägt eine Adresse ohne Zugang alle 30 Sekunden neu bei
   Clerk nach, die anderen alle 6 h, `CLEO_IDENTITY_TTL_S`.)
5. **Betrifft es alle?** Dann ist es die Einrichtung: `/status` zeigt
   `access_config` (siehe die Tabelle oben) oder das Dashboard
   `identity_lookup_failing` (siehe unten).

Eine freigegebene Adresse zählt vor der ersten Anmeldung **nichts**
(Zustand „noch nicht angemeldet“): ihre 12 Monate beginnen erst dann.

### „Ich komme nicht mehr an mein Postfach“

Zum Anmelden braucht man den Code aus der E-Mail. Gibt es das Postfach
nicht mehr (Firma gewechselt, Anbieter gekündigt) oder ist bei einer
versteckten Adresse von Apple die Weiterleitung aus, kommt die Person
nicht mehr hinein. Unter der Anmeldung steht darum unsere Adresse.

1. **Versteckte Adresse von Apple?** Dann kann sie es selbst richten:
   iPhone → Einstellungen → eigener Name → iCloud → „E-Mail-Adresse
   verbergen“. Dort die Adresse wieder einschalten, oder unter
   „Weiterleiten an“ ein Postfach wählen, das sie noch hat.
2. **Prüfen, dass sie es ist.** Wer die neue Adresse bestimmt, bekommt
   das Konto mit allen Videos. Mit Tarif: die Rechnung von Link schicken
   lassen, oder die letzten vier Ziffern der Karte (Stripe → der Kunde).
   Der Name allein reicht nicht. In der Beta: auf dem Weg nachfragen,
   auf dem ihr euch kennt.
3. **Clerk → Users → das Konto:** die neue Adresse als bestätigt
   (*verified*) hinzufügen, zur Hauptadresse (*primary*) machen und die
   alte entfernen, sonst kommt damit hinein, wer das Postfach später hat.
   Das Konto bleibt dasselbe, mit allen Videos und dem Vertrag.
4. **In der Beta:** die neue Adresse freischalten, die alte entfernen.
5. **Mit Tarif:** Steht unter „Verträge“ noch „Eine E-Mail kam zurück“
   oder „Eine E-Mail ging nicht raus“, dort „Noch einmal senden“. Der
   Vertrag geht jetzt an die neue Adresse.

Will die Person nur kündigen oder widerrufen, braucht sie dafür keine
Anmeldung: `/cancel` und `/withdraw` gehen mit Name und alter Adresse,
oder du trägst es ein wie einen Brief (unten).

**„Die Anmeldung ist gesperrt“:** Nach 10 falschen Codes sperrt Clerk ein
Konto für eine Stunde. Das geht von selbst vorbei. Soll es schneller gehen:
Clerk → Users → die drei Punkte beim Konto → *Unlock*.

### Du wirst nicht als Owner erkannt

Nach dem Anmelden fehlt „Admin“ in den Einstellungen, `GET /me` zeigt
`"owner": false`, das Dashboard antwortet 404. Prüfen: steht in
`CLEO_OWNER_EMAILS` genau die **primäre, bestätigte** Adresse deines
Clerk-Kontos (Tippfehler? `/status` meldet `owner_invalid`, wenn ein
Eintrag keine Adresse ist)? Ist `CLERK_SECRET_KEY` auf Railway gesetzt
(sonst `access_config identity_unavailable`) und nimmt Clerk ihn an
(sonst `access_config identity_refused`)? Bis es geht:
`CLEO_ACCESS_GATE=shadow` (niemand wird abgewiesen, auch du nicht), die
Beta-Liste über den Notweg mit dem Admin-Token pflegen.

### Minuten aufgebraucht (402 `quota_exceeded`)

Die Person hat in ihrem Freigabe-Monat ihre 300 Minuten hochgeladen.
Die Antwort nennt `resets_at`: dann beginnt ihr nächster Monat mit
neuen Minuten (im letzten der 12 Monate fehlt `resets_at`: es kommen
keine mehr). Gezählt wird nur die Länge hochgeladener Videos;
Bearbeiten und Exportieren kosten keine Minuten. Mehr für alle:
`CLEO_BETA_MINUTES` anheben. Für eine einzelne Person gibt es keinen
Hebel außer Entfernen und neu Hinzufügen — ihre nächste Anmeldung
startet dann neue 12 Monate mit vollen Minuten; nur bewusst einsetzen.
Du selbst hast keine Minutengrenze.

### Keine Exporte mehr (409 `export_limit`)

Ein Video lässt sich dreimal exportieren (`CLEO_EXPORTS_PER_VIDEO`,
DEPLOY.md 13), danach weder nochmal öffnen noch exportieren — auch mit
vielen Minuten übrig. Der letzte Export bleibt herunterladbar, bis das
Projekt gelöscht wird. Gewollt, kein Defekt: wer das Video noch anders
will, lädt es neu hoch (kostet wieder seine Minuten). Gescheiterte Exporte
zählen nicht; schreibt jemand „ich habe es nur einmal exportiert“, steht
die Zahl der fertigen Exporte am Projekt (`renders_ok`, ein Sofort-Export
kommt dazu). Lag es an uns, hilf einmalig selbst: mit dem Admin-Token gilt
die Grenze nicht. Damit das Projekt öffnen (die Person bearbeitet es, ihr
Export-Knopf bleibt zu) und exportieren:

```bash
curl -s -X POST -H "X-Admin-Token: $CLEO_ADMIN_TOKEN" $A/jobs/<id>/reopen
curl -s -X POST -H "X-Admin-Token: $CLEO_ADMIN_TOKEN" -H "Content-Type: application/json" \
  -d '{"client": "v2", "source": "stored"}' $A/jobs/<id>/render
```

Für alle mehr: die Variable anheben (gilt sofort, auch für Videos, die
schon am Ende sind); `0` schaltet die Grenze ab. Für dich gilt sie nicht.

### 429 `usage_limit` (Kostenbremse eines Kontos)

Nur mit `CLEO_COST_GUARD=on`. Ein Konto hat in 24 h mindestens sein
Tagesbudget (Beta: 22,50 USD) oder in 30 Tagen sein Monatsbudget
(45 USD) an Provider-Kosten verursacht. Eine Analyse, die scheitert,
zählt mit jedem Versuch mit: ihre Minuten gehen zurück, die Rechenzeit
hat sie gekostet. Die Konten einer freigegebenen
Adresse (Gmail-Varianten mit Punkten oder `+…`, ein neu angelegtes
Konto, auch eins, das inzwischen gelöscht ist) zählen zusammen: sie
teilen sich die Minuten der Freigabe und ein Budget — darum kann auch ein
Konto ohne eigene Kosten betroffen sein (Dashboard → Nutzer: dieselbe
Adresse). Neue Uploads, Exporte und
Nachtranskriptionen dieses Kontos warten bis `resets_at` (die Web-App
nennt die Uhrzeit); Bearbeiten und Herunterladen gehen weiter, Konten
anderer Adressen merken nichts. Mit einem neuen Freigabe-Monat beginnt auch ein
neues Budget: was im Vormonat verbraucht wurde, zählt für die 24 h
nicht mehr, für die 30 Tage höchstens der Vormonat — wer am letzten Tag
eines Monats alle Minuten nutzt, kann am ersten des nächsten weiter
machen. Damit daraus kein doppeltes Budget wird, gelten über den
Wechsel hinweg Obergrenzen: rund um einen Monatswechsel kann eine
Adresse bis zu 31,50 USD in 24 h und 51,75 USD in 30 Tagen
verursachen (`CLEO_GUARD_DAY_CEILING` 1,4 × Tagesbudget,
`CLEO_GUARD_MONTH_CEILING` 1,15 × Monatsbudget). Das Konto von eben
bleibt darunter: bei intensiver, ehrlicher Nutzung (1,52 USD je
30 Minuten) sind seine zweimal 300 Minuten 30,40 USD. An einer
Obergrenze kommt dasselbe 429 (`scope` `day` oder `month`), auch wenn
das Dashboard das Kostenlimit noch nicht als erreicht zeigt: es misst am
Budget, gezählt wie oben, nicht an der Obergrenze. Ein
ehrliches Konto erreicht seine Minutengrenze
lange vorher — trifft es jemanden, im Dashboard → Nutzer nachsehen
(Kosten heute, 7 und 30 Tage gegen das Limit, Videos): Endlosschleife,
Missbrauch, oder sind die Budgets zu knapp? Dann
`CLEO_GUARD_DAY_FACTOR` / `CLEO_GUARD_MONTH_FACTOR` anheben (gilt für
alle; die Obergrenzen wachsen mit). Warnungen im Dashboard:
`user_near_limit` (ab 50 % eines Budgets oder einer Obergrenze),
`user_at_limit`.

### 503 `beta_full_today` mit der Kostenbremse an (Notbremse)

Mit `CLEO_COST_GUARD=on` ist das die globale Notbremse: die
Provider-Kosten der letzten 24 h aller Konten (anonyme Jobs mitgezählt,
deine eigenen und Kosten-Tests nicht) haben `CLEO_BREAKER_USD_PER_DAY`
(100 USD) erreicht — keine neuen Uploads mehr, ab dem Doppelten auch
keine Exporte. Laufendes läuft zu Ende; **dich hält sie nie auf**.
`/status` meldet `spend_cap`, im Railway-Log steht einmal pro
Zustandswechsel eine ERROR-Zeile `[guard] BREAKER: …` (nur Zahlen), das
Dashboard zeigt die Bremse unter Kosten. Sie löst sich von selbst,
sobald die Summe der letzten 24 h darunter fällt. Bei 100 USD am Tag
ist das keine einzelne Freigabe, auch nicht mit mehreren Konten (alle
Konten einer Adresse teilen sich ein Budget, die Kostenbremse greift
viel früher). Rund um einen Monatswechsel kann eine Adresse bis
31,50 USD in 24 h verursachen: drei Adressen an ihrer Obergrenze an
einem gemeinsamen Wechseltag (am selben Monatstag zum ersten Mal
angemeldet) bleiben mit 94,50 USD plus Laufendem darunter, vier könnten
die Notbremse auslösen. Dashboard → Kosten und Nutzer ansehen — viele
neue Konten auf einmal? Mehrere Adressen mit demselben Wechseltag? Ein
Fehler, der Kosten erzeugt (Modal-Schleife)? Ist es echtes
Wachstum: `CLEO_BREAKER_USD_PER_DAY` anheben. Die harte Grenze bleiben
die Spend-Limits bei Modal, Anthropic und Groq.

### Schattenbetrieb auswerten (`shadow_refusals`)

Mit `CLEO_ACCESS_GATE=shadow` und/oder `CLEO_COST_GUARD=shadow` wird
niemand abgewiesen; das Dashboard zählt, was `on` abgelehnt hätte
(Warnung `shadow_refusals`, darin nach Grund). Erwartet:
`no_access` von Anmeldungen ohne Freigabe. `export_limit` kommt kaum vor:
die App bietet nach drei Exporten auch im Schattenbetrieb keinen weiteren
an, es bleiben ein alter Tab oder ein Aufruf an der App vorbei.
Unerwartet: `no_access` von
Leuten, die freigeschaltet sein sollten (→ „Ich bin freigeschaltet …“ oben),
`quota_exceeded` bei normaler Nutzung, Treffer der Kostenbremse bei
ehrlichen Konten. Erst wenn das ruhig ist, den Schalter auf `on`.

### `identity_lookup_failing` (Clerk antwortet nicht)

Das Backend konnte für Konten, die in der letzten Stunde aktiv waren,
die Adresse bei Clerk nicht nachschlagen. Wer schon einmal erkannt
wurde, behält seinen Zugang (die gespeicherte Adresse gilt weiter);
neue Konten warten, bis Clerk wieder antwortet. Prüfen: Clerk-Status,
`CLERK_SECRET_KEY` auf Railway (abgelaufen, gerollt, falsche Instanz?),
im Railway-Log `[identity] Clerk user lookup failed: HTTP …` (nur
Status oder Fehlerklasse). `HTTP 401` heißt: der Schlüssel ist falsch.

Trifft es dich selbst, bevor CleoCuts dich je erkannt hat, siehst du
diese Warnung nicht: „Admin“ fehlt in den Einstellungen, und
`/app/admin` sagt „Wer du bist, lässt sich gerade nicht prüfen“. Neue
Konten bekommen so lange beim Hochladen „Server ausgelastet“ (503
`server_busy`), nie „nicht in der Beta“. Nach dem Berichtigen dauert es
bis zu einer Minute.

### Adresse entfernen oder ganz löschen

Entfernen (das ✕ in der Beta-Liste oder `/admin/beta/remove`) stoppt
neue Uploads und Exporte sofort; Laufendes läuft zu Ende, Projekte
bleiben ansehbar. Die Adresse steht danach unten bei „Entfernt oder
abgelaufen“. **Löschen** (Löschanfrage nach DSGVO; die
Datenschutzerklärung verspricht es umgehend): dort „Löschen“, oder
`/admin/beta/remove` mit `"forget": true` — die Zeile mit der Adresse
verschwindet, die Minuten-Buchungen behalten nur eine anonyme
Freigabe-ID. Ein Konto der Person (falls es eins gibt) ist davon nicht
berührt. Soll auch das weg, nimm „Ein Konto löschen“ (gleich unten); die
Adresse geht dabei mit.

### Ein Konto löschen

Das kann jeder selbst: Einstellungen → „Deine Daten“ → „Konto löschen“.
Schreibt dir jemand, statt den Knopf zu nehmen (die Datenschutzerklärung
verspricht es umgehend): `/app/admin` → „Nutzer“ → die drei Punkte beim
Konto → „Konto löschen“. Beides geht auch, solange nichts verkauft wird.
Dein eigenes Konto lässt sich so nicht löschen.

Weg sind dann das Konto mit seinen Minuten, die Anmeldung bei Clerk, die
Adresse auf der Beta-Liste, alle Projekte und alle Videos, auch eins, an
dem Cleo gerade arbeitet. Was die Videos gekostet haben, bleibt 90 Tage in
der Statistik, aber ohne Konto. Was für einen Tarif dabei gilt, steht unten
bei „Verkauf und Verträge“.

- **Hat zuletzt ein anderes Konto dieselbe Freigabe genutzt** (dieselbe
  Gmail-Adresse mit Punkten oder `+…`, oder die Adresse ist zu einem anderen
  Konto gewandert), bleibt sie auf der Liste. Minuten und Kostenlimit
  gehören zur Freigabe, nicht zum Konto: Dort zählt weiter, was davon
  verbraucht ist, die Minuten bis zum Ende des Freigabe-Monats, die Kosten
  30 Tage lang, nur steht nicht mehr dabei, wessen das war. Geht die Adresse
  ganz von der Liste, ist auch das weg. Neue Minuten vergibst nur du (oben,
  „Minuten aufgebraucht“).
- **Clerk oder Stripe antwortet gerade nicht:** Das sagt die Seite, und es
  ist noch nichts passiert. Später noch einmal. Bleibt es bei Clerk dabei,
  prüf `CLERK_SECRET_KEY` auf Railway: Kennt der Schlüssel unsere Konten
  nicht (er gehört zu einer anderen Clerk-Instanz), löschen wir nichts,
  sonst bliebe dort die Anmeldung stehen.
- **„Wird gelöscht“ steht am Konto:** Es ist schon gesperrt, und der Rest
  geht von selbst, auch nach einem Neustart. Nichts tun.
- **Hängt es länger als eine Stunde,** kommt einmal am Tag eine Meldung
  (Log und Sentry): `[accounts] a deletion hangs for … h`. Dahinter steht,
  was fehlt: `plan` wartet auf Stripe, `sign-in` auf Clerk, `videos` auf
  den Speicher. Meist ist dort eine Störung oder ein Schlüssel falsch.
  Sobald es wieder geht, geht auch das Löschen weiter.
- **Nie ein Konto direkt bei Clerk löschen.** Dort geht nur die Anmeldung
  weg: Ein Tarif läuft weiter und wird abgebucht, Projekte und Videos
  bleiben liegen. Ist es schon passiert, nimm trotzdem den Knopf hier. Das
  Konto steht noch bei den Nutzern.
- **Nach dem Zurückspielen einer Sicherung** (DEPLOY.md 8.4) sind Konten
  wieder da, die seitdem gelöscht wurden. Bei Clerk fehlen sie. Lösch sie
  hier noch einmal.

## Verkauf und Verträge: was tun?

Nur mit Billing an (DEPLOY.md 7.9). Das meiste läuft von selbst: Mails,
Freischalten, Kündigungen, Widerrufe im ersten Monat samt Erstattung. Was
eine Entscheidung braucht, steht im Dashboard ganz oben unter **„Verträge“**:
ein Satz, was los ist, die Beträge und ein Knopf für alles, was geht. Der
violette ist der übliche Weg. Bevor Geld fließt oder ein Vertrag endet, kommt
eine Rückfrage mit dem genauen Betrag. Steht etwas Neues da, bekommst du eine
Mail, höchstens eine in 10 Minuten. **Am selben Tag ansehen:** Für eine
Erstattung lässt das Gesetz 14 Tage, das ist die „Frist“ in der Zeile. Was zu
niemandem passt, steht zugeklappt darunter und zählt nicht mit: Ausfüllen
kann das Formular jeder.

| Im Dashboard (`needs`) | Was los ist | Tun |
|---|---|---|
| Widerruf ohne Anmeldung, Kündigung ohne Anmeldung (`signed_out`) | Widerruf ohne Anmeldung, oder eine Kündigung ohne Anmeldung, während der laufende Monat noch nicht bezahlt ist. Der Vertrag verlängert sich schon nicht mehr | Passen Name und Adresse zum Vertrag? Widerruf: „… zurückgeben“ beendet sofort und erstattet. Kündigung: „Sofort beenden“, und was für den neuen Monat noch abgebucht wurde, geht von selbst ganz zurück. Sonst „Nichts zurückgeben“ oder „Erst am …“ und dem Absender schreiben |
| Widerruf nach der Frist (`late`) | die 14 Tage sind vorbei. Der letzte Tag gilt bis zum nächsten Mittag in Deutschland: Dann ist er auch für jemanden vorbei, der in Portugal oder Amerika sitzt | meist „Nichts zurückgeben“ und kurz antworten: Der Vertrag endet zum Monatsende. Aus Kulanz „Trotzdem zurückgeben“, und immer, wenn die Vertragsmail damals zurückkam: Dann hat die Person Vertrag und Belehrung nicht bekommen |
| Ganzer Vertrag widerrufen (`after_change`) | der ganze Vertrag widerrufen, nachdem der Tarif gewechselt wurde | Zahlen ansehen, „… zurückgeben“ |
| Wechsel zu … widerrufen (`change_withdrawn`) | ein Tarifwechsel widerrufen, der schon läuft | „Zurück zu …“: der alte Tarif gilt wieder. Nach oben gewechselt: der Rest geht zurück. Nach unten gewechselt: im laufenden Monat ohne Aufpreis, ab dem nächsten zum alten Preis. Fehlt der Knopf (Wechsel bei Link, der den Monat nicht neu begonnen hat): in Stripe von Hand, dann „Schon erledigt“ und der Person schreiben |
| Passt zu mehreren Verträgen (`several`) | mehrere Verträge zu einer Adresse | den richtigen antippen, der Knopf nimmt dessen Betrag. Bei einer Kündigung enden alle von selbst |
| Kündigung oder Widerruf von einer anderen E-Mail (`similar`) | zu der Adresse gibt es keinen Vertrag, aber einen, der passen könnte: derselbe Name, oder dieselbe Adresse bis auf ein `+…`. Oft wurde mit einer versteckten Adresse gekauft | Nur wenn du sicher bist: „Zuordnen“. Dann gilt es für diesen Vertrag, ab dem Tag, an dem es kam. Ein Widerruf steht danach als eigener Fall da, mit dem Betrag. Der Name allein beweist nichts, die Mail fragt schon nach der Adresse oder der Rechnung vom Kauf: im Zweifel darauf warten |
| Passt zu niemandem, nach einem Brief: Kein Vertrag zu dieser E-Mail (`no_contract`) | zu der Adresse gibt es keinen Vertrag | Die Mail fragt schon nach der Adresse oder der Rechnung vom Kauf. Kommt die Antwort: mit dem **Tag der ersten Erklärung** neu eintragen (unten), dann „Gesehen“. Was danach abgebucht wurde, geht dabei zurück |
| Kündigung aus wichtigem Grund (`extraordinary`) | endet spätestens zum Monatsende | Grund lesen. Hat die Person recht, „Heute beenden“: Der Vorschlag ist das Geld für die Tage, die übrig sind, den Betrag kannst du ändern. Ist der Vertrag inzwischen zu Ende, die Tage nach der Kündigung in Stripe erstatten, dann „Schon erledigt“ |
| Eine Erstattung hat nicht geklappt (`refund_failed`) | Stripe hat sie abgelehnt, oder die Bank hat sie zurückgeschickt, auch Wochen später. Oder sie wartet seit zwei Stunden auf etwas davor | Guthaben und Rechte des Schlüssels prüfen, „Noch einmal versuchen“ (eine wartende geht damit los) |
| Bei Stripe hängt etwas (`stripe_failed`) | eine Erklärung ist seit einer Stunde bei Stripe nicht angekommen, oder Stripe nimmt nach einem widerrufenen Wechsel den alten Tarif nicht zurück (die Erstattung geht trotzdem raus) | Es wird weiter versucht. Dauert es an: Schlüssel und Log prüfen; beim Wechsel in Stripe den alten Preis von Hand setzen, dann „Noch einmal versuchen“ |
| Eine E-Mail ging nicht raus (`mail_failed`) | Adresse abgelehnt oder 48 Stunden ohne Erfolg | „Noch einmal senden“, sonst die Person anders erreichen. Ein Vertrag geht dabei an die Adresse, die das Konto jetzt hat: Ist die alte falsch, erst bei Clerk ändern (oben, „Ich komme nicht mehr an mein Postfach“). Solange ein Tarif auf seinen Vertrag wartet, versuchen wir es jede Stunde weiter: Geht er raus, erledigt sich der Fall von selbst |
| Eine E-Mail kam zurück (`mail_failed`, `why`: `bounced`) | Die Mail mit dem Vertrag ist nicht angekommen: Tippfehler in der Adresse, Postfach weg oder Weiterleitung aus. Bezahlt ist, der Tarif läuft | „Noch einmal senden“, wie eine Zeile höher. Kommt sie wieder zurück, die Person anders erreichen: Den Vertrag gibt es auch auf ihrer Seite „Konto“ |
| Eine E-Mail wurde als Spam gemeldet (`mail_failed`, `why`: `complained`) | Die Mail mit dem Vertrag kam an, aber die Person hat sie als Spam gemeldet, vielleicht aus Versehen. Seitdem schickt Resend ihr nichts mehr von uns | Der Person selbst kurz schreiben. Will sie unsere Mails, hebt „Noch einmal senden“ die Sperre auf. Sonst „Schon erledigt“ |
| Zu viele Formulare an einem Tag (`mail_held`) | an eine Adresse gingen heute schon 10 Bestätigungen, oder an Adressen, die niemandem bei uns gehören, zusammen 10 in einer Stunde oder 30 am Tag | die Erklärung zählt trotzdem. Meist Unfug, „Gesehen“ |
| Bezahlt, aber der Tarif startet nicht (`not_unlocked`) | seit einer Stunde ohne Vertragsmail, also ohne Tarif. Wir versuchen sie jede Stunde weiter. Startet nach 7 Tagen immer noch nichts, geht alles von selbst zurück, und die Person bekommt eine Mail. Bei einem Tarifwechsel fällt nur der Wechsel weg, der alte Tarif läuft weiter | Resend ansehen, „Noch einmal versuchen“. Lehnt Resend nur diese Adresse ab: wie bei „Eine E-Mail ging nicht raus“. Geht es gar nicht: „… zurückgeben“ macht das sofort und nicht erst nach 7 Tagen |
| Ein Abo ohne Bestellung (`order_lost`) | ein Abo bei Stripe, dessen Bestellung wir nicht kennen (zum Beispiel nach einem alten Backup) | Sicherung prüfen; sonst in Stripe kündigen und erstatten, dann „Schon erledigt“ |
| Link hat … zurückgegeben (`foreign_refund`) | Link oder jemand im Stripe-Dashboard hat einen Teil erstattet, oder einen früheren Monat ganz. Der Vertrag läuft weiter | „Weiterlaufen lassen“, oder „Vertrag beenden“ mit dem Geld für die Tage, die übrig sind |
| Die Bank hat … zurückgeholt (`dispute_lost`) | die Bank hat eine Zahlung zurückgeholt, aber nicht die für den laufenden Monat | wie bei Link |
| Ein Kunde kann sich nicht mehr anmelden (`sign_in_gone`) | jemand hat das Konto bei Clerk von Hand gelöscht. Der Tarif läuft weiter und wird abgebucht, und der Kunde kommt nicht mehr rein, um zu kündigen. Geprüft wird stündlich, gemeldet erst, wenn es zweimal hintereinander fehlt. Ist das Konto wieder da, geht die Zeile von selbst | „Vertrag beenden“ mit dem Geld für die Tage, die übrig sind, und der Person kurz schreiben. Der Knopf fragt Clerk vorher noch einmal und beendet nichts, wenn es das Konto doch gibt. Dann unter „Nutzer“ „Konto löschen“, das nimmt auch Projekte und Videos mit. Konten nie bei Clerk löschen, immer mit diesem Knopf |
| Ein Konto mit Tarif wurde gestoppt (`guard_stopped`) | ein Kunde mit Tarif wurde von der Kostenbremse angehalten, oder von der Notbremse für alle | **Sofort schreiben** („E-Mail schreiben“), das versprechen die AGB: was aufgefallen ist, oder dass es an uns lag. Dann „Minuten geben“ und die Grenze anheben |
| Tarif bei Link gewechselt (`outside_change`) | bei Link oder in Stripe gewechselt | der neue gilt schon, Vertragsmail ist raus. Steht da, dass der alte noch gilt (nicht bezahlt, oder ein Preis, den wir nicht kennen): in Stripe nachsehen |
| Nach dem Ende abgebucht (`charged_after_end`) | nach dem Ende wurde noch ein Monat abgebucht | geht von selbst zurück, „Gesehen“ |
| Eine alte Rechnung lässt sich noch bezahlen (`invoice_open`) | der Vertrag ist zu Ende, aber Stripe hat seine offene Rechnung nicht storniert. Zahlt sie jemand, geht das Geld von selbst zurück | In Stripe die Person suchen, die offene Rechnung öffnen, „⋯“ → „Rechnungsstatus ändern“ → „Stornieren“. Dann „Noch einmal versuchen“ |
| Eine Einstellung bei Stripe fehlt (`portal_open`) | das Stripe-Portal ließ sich nicht einstellen | Portal in Stripe einmal speichern, Recht „Customer portal“ des Schlüssels prüfen |
| … wird gerade nicht verkauft (`price_wrong`) | ein Preis passt nicht mehr, dieser Tarif wird nicht verkauft | DEPLOY.md 7.9, Tabelle `reason` |
| Bei Stripe klappt etwas nicht mehr (`stripe_broken`) | etwas geht nicht mehr, was schon ging (`why` wie `stripe_…` in DEPLOY.md 7.9); solange kann der Verkauf ruhen | beheben, was der Grund sagt. Geprüft wird alle fünf Minuten, der Fall erledigt sich dann von selbst |

**Widerruf oder Kündigung per Brief, Mail oder über den Link-Support:** noch
am selben Tag unter „Verträge“ → „Brief oder E-Mail eintragen“, mit dem Tag,
an dem es ankam. Dann läuft es wie über die Seite, auch die Bestätigung.

**Wer ist das?** Über der Liste „Nutzer“ ist ein Suchfeld: ein Stück der
E-Mail-Adresse, der Name im Vertrag oder eine Nummer (Bestellung `o_…`, bei
Stripe `sub_…`, `cus_…`, `in_…`). So findest du auch jemanden, der mit einer
versteckten Adresse gekauft hat und dir von der eigenen schreibt.

**Minuten oder einen Export zurückgeben** (es lag an uns): Nutzer → die drei
Punkte in der Zeile. „Minuten geben“ gibt es mit Tarif, für diesen Monat oder
den nächsten. „Export zurückgeben“ braucht den Link zum Video: Die Person
schickt ihn dir aus der Adresszeile.

**Ein Konto löschen, zu dem ein Tarif gehört** (wie es geht, steht oben unter
„Ein Konto löschen“): Der Tarif endet sofort. Zurück geht dabei nichts, außer
er ist bezahlt und noch gar nicht gestartet: dann alles, von selbst. Die Person
bekommt eine Mail darüber. Will sie widerrufen und Geld zurück, trag das zuerst
ein („Brief oder E-Mail eintragen“) und lösch danach. Widerruft jemand noch in
seinen 14 Tagen, der selbst gelöscht hat, kommt das als „Widerruf ohne
Anmeldung“ auf die Liste. Bestellungen, Verträge und Mails bleiben als Nachweis.

**Notweg, wenn das Dashboard nicht geht** (`$A` = `https://api.cleocuts.com`):

```bash
curl -s -H "X-Admin-Token: $CLEO_ADMIN_TOKEN" "$A/admin/contracts?view=open"
curl -s -X POST -H "X-Admin-Token: $CLEO_ADMIN_TOKEN" -H "Content-Type: application/json" \
  -d '{"id": "d_…", "action": "retry"}' $A/admin/contracts/act
```

Jede Zeile nennt unter `actions` ihre Knöpfe und unter `proposal`, was sie
ergeben (Cent: `back` zurück, `kept` behalten): `withdraw_now` widerruft und
erstattet (bei mehreren Verträgen mit `order_id` aus `orders`), `end_now`
beendet heute (`amount`: Cent, die zurückgehen), `undo_change` holt den alten
Tarif zurück, `assign` ordnet eine Erklärung dem Vertrag zu, um den es geht
(ebenso `order_id` aus `orders`), `retry` versucht es noch einmal, `dismiss`
heißt gesehen, gern mit `note`. Genauso per `POST`:

| Aufruf | Inhalt |
|---|---|
| `/admin/contracts/enter` | `{"kind": "withdraw", "received_on": "2027-01-12", "name": "…", "email": "…"}` |
| `/admin/users/search` | `{"q": "…"}` (E-Mail, Name oder Nummer; antwortet wie `/admin/users`) |
| `/admin/credits/minutes` | `{"user_id": "user_…", "minutes": 30, "period": "now", "reason": "…"}` (`next`: im nächsten Monat) |
| `/admin/credits/export` | `{"job_id": "…"}` |
| `/admin/accounts/delete` | `{"user_id": "user_…", "confirm": true}`. `"done": false`: Der Rest geht von selbst. 502: Stripe (`bad_gateway`) oder Clerk (`clerk_unavailable`) antwortet nicht, und es ist noch nichts passiert: später noch einmal. 409: das eigene Konto. Geht auch ohne Billing |

**Den Verkauf anhalten:** Dashboard → „Verkauf“ → „Pausieren“, genauso geht er
weiter. Laufende Verträge merken davon nichts. Steht dort „Der Verkauf steht
still“, nennt die Karte, was fehlt. Geht das Dashboard nicht:
`CLEO_SALE_PAUSED=1` auf Railway. Nie Billing ausschalten.

### Was das Log dazu sagt

Nur Zahlen, Codes und unsere eigenen Nummern (`o_` Bestellung, `d_`
Erklärung, `r_` Erstattung, `m_` Mail).

| Log-Zeile | Bedeutung | Tun |
|---|---|---|
| `[orders] o_… unlocked (mail)` | bezahlt, Vertrag zugestellt, Tarif läuft (`pdf`: über das PDF) | — |
| `[orders] o_… no payment page: …` | Stripe hat keine Zahlungsseite gemacht, nichts bestellt | oft hintereinander: AGB-Link in Stripe, Preise und Rechte des Schlüssels |
| `[orders] o_… was paid after it was over: … go back` | zu spät oder doppelt bezahlt, alles geht zurück | — |
| `[orders] o_… is paid for an hour and has not started` (ERROR) | `not_unlocked` auf der Liste | siehe oben |
| `[orders] o_… never started: everything goes back`, `[contracts] change o_… never started: the old plan goes on` | 7 Tage bezahlt und nicht gestartet, oder du hast es zurückgegeben: Das Geld geht zurück | — |
| `[orders] o_… is over, but Stripe keeps … invoice(s) of it open` (ERROR) | `invoice_open` auf der Liste | siehe oben |
| `[mail] … not sent yet: …, again in … s` | der Maildienst antwortet gerade nicht | — |
| `[mail] the mail service refuses our key, domain or plan` (ERROR) | Schlüssel falsch, Domain nicht bestätigt oder Kontingent leer: **es geht keine Mail raus, kein Tarif startet** | sofort bei Resend nachsehen |
| `[mail] mails are waiting, but RESEND_API_KEY or CLEO_MAIL_FROM is missing` (ERROR) | wie es sagt | Variablen prüfen |
| `[mail] … given up: …` (ERROR) | `mail_failed` auf der Liste | siehe oben |
| `[mail] … doesn't get out: …, tried every hour` (ERROR) | dasselbe bei einem Vertrag, auf den ein Tarif wartet: Wir versuchen es weiter | siehe oben |
| `[mail] … came back: …` (ERROR) | auch `mail_failed` auf der Liste: Eine Vertragsmail ist nicht angekommen (`bounced`, `failed`, `suppressed`) oder wurde als Spam gemeldet (`complained`) | siehe oben |
| `[contracts] cancel d_… not done yet: stripe_…` | Kündigung gespeichert, Stripe kommt noch | — |
| `[contracts] refund r_… failed: …` (ERROR) | `refund_failed` auf der Liste | siehe oben |
| `[contracts] the preview of a change says A / B, we say C: not offered` (ERROR) | Stripe rechnet einen Wechsel anders als wir; niemand wird belastet, der Wechsel geht nicht | melden, nicht umgehen |
| `[contracts] change o_… cost A cents, the page said B` (ERROR) | es wurde mehr abgebucht als angezeigt | den Unterschied in Stripe erstatten und melden |
| `[contracts] <Teil>: Stripe doesn't answer (…), again in a minute` | Stripe-Ausfall, nichts geht verloren | — |
| `[contracts] customer portal set: …` | das Portal war anders eingestellt und ist wieder richtig | — |
| `[contracts] … failed: <Fehlerart>` (ERROR) ohne „Stripe“ | ein Fehler bei uns | melden |

## Speicherregel (`CLEO_STORAGE_RULE`): was sagt das Log?

30 Tage bearbeiten, 90 Tage fertiges Video (DEPLOY.md Abschnitt 14; dort
auch Einschalten und Zurück). Der Lauf kommt nach jedem Start und dann
stündlich:

| Log-Zeile | Bedeutung | Tun |
|---|---|---|
| `[retention] storage rule report: would delete never_exported N project(s) B bytes, editing_over …, video_over …` | Probebetrieb: nichts wird gelöscht. Jetzt fällig wären N nie exportierte Projekte (ganz), exportierte (nur Aufnahme und Arbeitsdateien) und solche, deren fertiges Video abgelaufen ist (ganz) | nach zwei, drei Tagen die Vorgabe auf `on` stellen (DEPLOY.md 14.1, Schritt 5) — bis dahin löscht keine Regel |
| `[retention] storage rule on: deleted never_exported …` | das ist in diesem Lauf gegangen (keine Zeile = nichts war fällig) | — |
| `[retention] storage rule: N project(s) failed (…), tried again at the next sweep` (ERROR) | bei N Projekten kam ein Fehler dazwischen; in der Klammer steht seine Art | einzeln: abwarten; jede Stunde wieder: Datenbank und R2-Zugang prüfen. `FinishedVideoMissing`: das fertige Video fehlt im Speicher, die Aufnahme bleibt liegen — nachsehen, warum es fehlt, bevor `on` weiterläuft (`report` hält alles an) |
| `[media] GC STUCK — jobs/…/edit/ …` (ERROR) | Aufnahme oder Arbeitsdateien eines abgelaufenen Projekts lassen sich nicht löschen (10 Versuche) | R2-Zugang prüfen; es wird weiter versucht |

**Kunde: „Nochmal bearbeiten“ oder Exportieren geht nicht mehr**
(`media_expired`): die 30 Tage seit dem Upload sind vorbei, die Aufnahme
ist gelöscht oder wird es in den nächsten Stunden. Zurückholen geht nicht;
das fertige Video bleibt bis `keep_until` herunterladbar. Zum Ändern das
Video neu hochladen.

## Task-Warteschlange (WP4, nur mit `CLEO_TASK_QUEUE=1`)

Die Warteschlange (DEPLOY.md Abschnitt 11) hat keinen eigenen
GitHub-Check; offene Breaker und gehäuft scheiternde Analysen meldet
`/status` (`breaker_open`, `analyses_failing`). Sonst beobachtet wird
über das Railway-Log und `GET /admin/queue` (Header `X-Admin-Token`:
Zähler pro Art, Alter des ältesten wartenden Tasks, Breaker, führender
Prozess). Die ERROR-Zeilen gehen mit `SENTRY_DSN` auch an Sentry. Die
Signale:

| Log-Zeile / Wert | Bedeutung | Tun |
|---|---|---|
| `[queue] ingest: queued N (oldest S s), running R/L; render: …` (alle 5 min) | Lage der Warteschlange | `oldest` über ~10 min bei `running` < Limit: steht dahinter `breakers not closed: …`, nimmt dieser Dienst nichts an oder antwortet nicht (Zeilen unten), sonst hängt der Dispatcher: Log nach `[leader]` durchsuchen, notfalls Backend neu starten (nichts geht verloren) |
| `[leader] … leads …` | dieser Prozess führt (nach jedem Start genau einmal) | — |
| `[leader] LEADERSHIP LOST` | die Leader-Verbindung zu Postgres ist weg | kommt sie nicht binnen einer Minute wieder (`leads`), Postgres prüfen |
| `[leader] took over: N job(s) …` | beim Start liegengebliebene Jobs neu eingereiht oder abgeschlossen | nur nach Umschalten/Restore erwartet |
| `[reaper] task … a deploy ended the process that had it → queued` | nach einem Deploy: der neue Server beginnt von vorn, was der alte in der Hand hatte | — |
| `[reaper] task … the process that had it is gone → queued` | der Server ist abgestürzt oder neu gestartet; der Task läuft erneut (ein Versuch) | gelegentlich normal; häufig → Railway-Log auf den Grund ansehen (meist Speicher) |
| `[reaper] task … lease expired … → queued` | ein Worker ist verschwunden (Hänger, mehrere Neustarts hintereinander); der Task läuft erneut | gelegentlich normal; häufig → Worker hängen |
| `… → dead` (ERROR) | ein Task hat alle Versuche verbraucht: Analyse → Fehler + Erstattung, Render → zurück in den Editor | **Ops inspect** (Fehlercodes unter „analyses and renders“, Lage unter „task queue now“) — zusammengefasst, ohne IDs. **Nie die Job-ID eines echten Nutzers in einen öffentlichen Workflow kopieren** (Kosten-Test `inspect_jobs` / `delete_jobs`): mit ausgeschalteten Accounts öffnet die ID das Projekt, und das Log ist öffentlich (der Kosten-Test weist solche IDs ab). Einen einzelnen Job nur lokal mit dem Admin-Token ansehen |
| `[finalizer] task … not settled yet` | Abschluss eines Tasks scheiterte (meist DB), wird alle 2 s wiederholt | wiederholt über Minuten → Datenbank prüfen |
| `[ears] ours failed: … — Groq steps in` | unsere eigene Spracherkennung hat nicht geantwortet, Groq hat diese Aufnahme aufgeschrieben | wie `/status` `ears_failed` |
| `[groq] BREAKER OPEN until …` (ERROR) | Groq lehnt ab (Stundenkontingent / 429-Serie), und eine eigene Spracherkennung gibt es nicht oder sie fällt auch aus; Analysen warten, eine fragt alle paar Minuten nach; nach 2 h (`CLEO_PROVIDER_HOLD_S`) Fehler + Erstattung | `ears_failed` beheben; steht `CLEO_EARS` auf `groq`: die Variable löschen (DEPLOY.md 11.6) |
| `[modal] UNAVAILABLE — breaker open until …` (ERROR) | Modal nimmt nichts an (Ausgabenlimit, gedrosselt, nicht erreichbar); Exporte warten bis zu 30 min, Analysen auf Modal bis zu 2 h, eine Anfrage alle paar Minuten. Weiter geht es, sobald Modal eine davon begonnen hat (`[modal] breaker closed`) | siehe „Modal spend limit reached“; sonst status.modal.com |
| `[…] task … given up after waiting …` (ERROR) | ein Video hat so lange gewartet, wie es darf (`CLEO_PROVIDER_HOLD_S`, Exporte `CLEO_RENDER_HOLD_S`): Analyse → Fehler + Erstattung, Export → zurück in den Editor | die Zeile des Dienstes darüber |
| `[groq] audio budget: … analyses wait` | das eigene Stundenbudget ist voll, Analysen warten | nur Stoßzeiten; dauerhaft → eigene Spracherkennung (DEPLOY.md 11.6), für sie gilt es nicht |
| `[llm] SPEND LIMIT hit in …` / `[llm] SPEND LIMIT REACHED — breaker open` (ERROR) | Anthropic-Ausgabenlimit erreicht (das des Kontos oder ein selbst gesetztes) oder Guthaben leer; Analysen warten (nach 30 min, `CLEO_LLM_HOLD_S`, ohne LLM-Schritte, `processing_warnings`), Renders ohne Hooks/Caption | Anthropic Console → Billing: Guthaben aufladen; Limits: erhöhen. Der Breaker prüft stündlich selbst |
| `[llm] … try 2 in 12 s` | Claude ist gerade überlastet oder bekommt zu viele Anfragen auf einmal (429, 529). Die Analyse wartet 10 bis 60 s und versucht es bis zu viermal, höchstens 2,5 min je Schritt. Danach läuft sie ohne den Schritt weiter (`llm_skipped`) | nichts. Kommt es oft vor: Anthropic Console → Limits |
| `[llm] ANTHROPIC KEY REJECTED in …` (ERROR) | Anthropic lehnt den Key ab (401/403: gelöscht, widerrufen, keine Berechtigung); der Schritt fällt weg, am Job `processing_warnings` (`llm_skipped:caption` …): Exporte ohne Post-Text | wie `/status` `anthropic_key` |
| `[llm] ANTHROPIC_API_KEY is not set` (ERROR, beim Start) | kein Anthropic-Key auf Railway: Exporte ohne Post-Text und Hashtags, keine Bonus-Clips | wie `/status` `anthropic_key` |
| `[keys] … REJECTED by …` (ERROR) | die stündliche Key-Prüfung (Modell-Liste, kostet nichts): der Provider lehnt den Key ab | wie `/status` `anthropic_key` / `groq_key` |
| `[spend] DAILY SPEND CAP REACHED` / `TWICE THE DAILY SPEND CAP` / `spend under the daily cap again` (ERROR) | der Tagesdeckel greift bzw. ist wieder offen (eine Zeile pro Prozess und Wechsel, nur Zahlen) | siehe „Tagesdeckel für Ausgaben“ |
| `[backup] Postgres backup FAILED` / `[backup] pruning old backups failed` / `[retention] … failed` / `[media] orphan sweep failed` / `[events] pruning failed` (ERROR) | der nächtliche Dump bzw. das Aufräumen (abgelaufene Projekte, alte Dumps, Modal-Ordner, Medien gelöschter Projekte, alte Ereignisse) ist gescheitert; nächste Stunde (Medien: nächste Woche) neuer Versuch | einzeln: abwarten; bleibt es, meldet `/status` nach 36 h `backup_stale` (der Dump); `[retention] sweep failed` (abgelaufene Projekte) meldet es sofort als `cleanup_failing`; das andere meldet nur diese Zeile — Grund steht in der Zeile (R2-Zugang, Datenbank) |
| `[worker] PROTOCOL MISMATCH` / `SCHEMA BEHIND` (ERROR) | Deploy-Versatz zwischen API und Worker; wird wiederholt | nur kurz nach Deploys erwartet |
| `[queue] NOT STARTING` | `CLEO_EXECUTOR_RENDER=modal` (gibt es nicht), oder `CLEO_EXECUTOR_INGEST=modal` ohne `CLEO_MEDIA_BACKEND=r2` / `MODAL_TOKEN_ID` (der Grund steht in der Zeile) | Variable löschen bzw. die fehlende setzen (DEPLOY.md 11.5) |
| `[modal] ANALYSIS ANALYZE_UNAVAILABLE — job …` (ERROR) | nur mit `CLEO_EXECUTOR_INGEST=modal`: Modal nimmt die Analyse nicht an — Grund „hasn't started the analysis … runs no container“ (Ausgabenlimit, Kontingent), ein Auth-Fehler oder Modal ist nicht erreichbar; die Analyse wartet, ohne einen Versuch zu verbrauchen, nach 2 h Fehler + Erstattung. Steht dort „no sign of life …“, ist es die Zeile `ANALYZE_STALLED` / `ANALYZE_UNAVAILABLE` unten | Modal-Billing / Token prüfen; notfalls `CLEO_EXECUTOR_INGEST` löschen |
| `[modal] analyze_r2 IS NOT DEPLOYED` (ERROR) | analyze_r2 fehlt (NotFoundError); Analysen laufen 10 min lang auf Railway (lokales Limit 2, Plattenprüfung), dann neuer Blick | "Deploy Modal render" laufen lassen (Warnung `analyze_r2 not deployed`? → Secret `cleocuts-ai` anlegen, DEPLOY.md 11.5) |
| `[modal] ANALYSIS ANALYZE_STALLED` / `ANALYZE_UNAVAILABLE` (ERROR) | ein Modal-Aufruf ohne Lebenszeichen, am Grund zu erkennen: „no sign of life …“ (`ANALYZE_UNAVAILABLE`: kein Start in `CLEO_MODAL_LIFE_START_S`), „went silent …“ (`ANALYZE_STALLED`: Herzschlag seit `CLEO_MODAL_LIFE_SILENCE_S` weg) oder „is stuck …“ (`ANALYZE_STALLED`: die Analyse hängt seit `CLEO_MODAL_STUCK_S`): Versuch abgebrochen, neuer Versuch auf frischem Container | einzeln normal (Kaltstart, verlorener Container); gehäuft → Modal-Status, `modal app logs cleocuts-render`. ops-inspect zeigt diese Codes unter „analyses and renders“ nur, wenn auch der letzte Versuch so endete; abgebrochene Versuche, deren Wiederholung klappte, stehen nur im Railway-Log (`ANALYSIS ANALYZE_STALLED`, `no sign of life`) |
| `[modal] ANALYSIS ANALYZE_TIMEOUT` (ERROR) | Analyse auf Modal über ihre Frist / Modals Funktions-Timeout; Fehler + Erstattung, kein neuer Versuch | gehäuft → Modal-Log (`modal app logs cleocuts-render`); Frist (`CLEO_MODAL_ANALYZE_DEADLINE_S_*`) prüfen |
| `[modal] ANALYSIS MODAL_FAILED` (ERROR) | Container abgestürzt / verdrängt; neuer Versuch | gehäuft → Modal-Log, bei OOM `memory` in `analyze_r2` erhöhen |
| `[modal] analysis fc-… of job … stopped (…)` / `[modal] export fc-… …` | ein Modal-Aufruf, auf den niemand mehr wartet, wurde abgebrochen (Deploy, Absturz, Lease abgelaufen, Task beendet, Job gelöscht, Start-Durchlauf) | — (gehäuft `lease expired` → Railway-Neustarts/Hänger) |
| `[job …] analysed here, not on Modal` | ein Job von vor R2 (Upload als Datei auf Railway) wird lokal analysiert | — |

## Meldungen rechtswidriger Inhalte (Art. 16–18 DSA)

Meldungen kommen an die Kontakt-E-Mail (Impressum, Abschnitt „Rechtswidrige
Inhalte melden“, Anker `/imprint#melden`). Ablauf:

1. **Eingang bestätigen**, sofort, wenn der Absender eine E-Mail-Adresse
   angegeben hat (Art. 16 Abs. 4 DSA).
2. **Projekt finden.** Die ID ist der letzte Teil des Projekt-Links
   (`cleocuts.com/app/p/<id>` oder `/app/edit/<id>`) oder der Teil nach
   `/jobs/` in einem Download- oder Ansehen-Link
   (`api.cleocuts.com/jobs/<id>/download`). Ansehen:
   `curl -H "X-Admin-Token: $CLEO_ADMIN_TOKEN" https://api.cleocuts.com/jobs/<id>`
3. **Ein Mensch prüft**, nichts entscheidet automatisch. Ist der Inhalt
   rechtswidrig oder verstößt er gegen die Nutzungsbedingungen: löschen mit
   `curl -X DELETE -H "X-Admin-Token: $CLEO_ADMIN_TOKEN" https://api.cleocuts.com/jobs/<id>`.
   Das entfernt das Projekt mit allen Dateien sofort; die nächtlichen
   Datenbank-Backups enthalten keine Videos und laufen in 15 Tagen aus.
4. **Dem Absender antworten**: die Entscheidung und dass er ihr an dieselbe
   Adresse widersprechen kann; einen Widerspruch erneut prüfen (Art. 16
   Abs. 5 DSA). Eine Begründung an den Hochladenden (Art. 17 DSA) geht erst,
   wenn es Konten mit E-Mail gibt.
5. **Gefahr für Leib oder Leben?** (Art. 18 DSA) Den Verdacht sofort dem BKA
   melden, der zentralen Stelle nach § 13 DDG, über dessen DSA-Meldeportal.
   Betrifft es einen anderen EU-Staat: dessen Polizei; ist das unklar:
   Europol.
6. Ein Werkzeug, um einen anonymen Hochladenden zu sperren, gibt es noch
   nicht (die AGB behalten es sich nur vor).
7. **E-Mails löschen**, sobald der Fall erledigt ist (Datenschutz § 6), außer
   eine Aufbewahrungspflicht gilt. Projekt-IDs, IP-Adressen oder E-Mails nie
   öffentlich posten (nicht in Issues, nicht in Workflow-Logs).

## Wenn viele Kunden kommen

Welche Grenze zuerst kommt, von oben nach unten (Stand Dezember 2026).
„Kunde“ heißt hier: nutzt alles, 8 Minuten Handyvideo am Tag. Wer weniger
nutzt, zählt weniger; an einem vollen Tag kommt jede Grenze früher.

| Grenze | Reicht für etwa | Danach | Ansehen | Tun |
|---|---|---|---|---|
| Groq, freier Zugang (100 Anfragen am Tag): nur als Reserve, oder mit `CLEO_EARS=groq` | höchstens 50 Videos von 10 Minuten am Tag | Analysen warten bis zu 2 h, dann Abbruch (Minuten zurück) | Warnung im Dashboard (`groq_low`, unter 30 %); genau: Actions → **Compare AI models**, `steps`: `limits` | `ears_failed` beheben, `CLEO_EARS` löschen (DEPLOY.md 11.6). Mehr verkauft Groq zur Zeit nicht: Fällt unsere eigene Spracherkennung aus, reicht die Reserve für diese 50 Videos |
| Ausgabenlimit bei Modal | 35 Kunden je 100 USD im Monat (12 Cent je 10 Minuten); mit eigener Spracherkennung 32 (13 Cent) | nichts läuft mehr: Analysen warten bis zu 2 h, Exporte 30 min, dann Abbruch | Dashboard → Kosten → „Dieser Monat bei Modal“ (geschätzt), Warnungen ab 50 % (wenn es zu schnell geht) und 80 %; genau: modal.com/settings/usage | das Dreifache eines erwarteten Monats eintragen, dort und als `CLEO_MODAL_LIMIT_USD` („Modals Monatslimit“ oben) |
| Freies TiB bei Modal | 480 Videos von 10 Minuten im Monat, 20 Kunden | alles läuft weiter, jedes Video kostet 8,6 Cent mehr | dort, „Network Egress“ | nichts: unsere Zahlen enthalten es von Anfang an. Ab etwa 120 Kunden Modals Team-Tarif vergleichen (10 TiB frei) |
| Notbremse, `CLEO_BREAKER_USD_PER_DAY` = 100 (ohne Kostenbremse der Tagesdeckel, 25) | 700 Kunden; 500, wenn jeder dreimal exportiert | keine neuen Uploads, für alle | Dashboard → Kosten, `/status` `spend_high` | das Dreifache eines normalen Tages eintragen, `CLEO_SPEND_ALERT_USD_PER_DAY` auf die Hälfte davon |
| Datenbank mit 5 GB | 30.000 Projekte (je 125 KB) | nichts lässt sich mehr speichern | Railway → Postgres → Volume | `CLEO_STORAGE_RULE=on`: reicht so für 1.200 Kunden. Mit `report` füllen 1.000 Kunden sie in gut fünf Wochen. Danach Volume vergrößern |
| Plätze auf Modal: 40 Analysen, 40 Exporte zugleich | in der Stunde 880 Analysen und 1.800 Exporte von 10 Minuten (gerechnet). 200 Uploads in derselben Minute: das letzte Video ist nach 13 Minuten fertig, bei 540 in zehn Minuten nach 28 (mit unserer echten Warteschlange simuliert) | 500 Analysen und 200 Exporte warten, dann „Unsere Server sind gerade ausgelastet“ | Actions → **Ops inspect**, „task queue now“ | `CLEO_MAX_RUNNING_INGEST`, `CLEO_MAX_RUNNING_RENDER`; Modal erlaubt 250 Container zugleich, wir brauchen höchstens 90 |
| Ein Konto: 2 Videos in Arbeit (`CLEO_MAX_ACTIVE_PER_USER`), 20 Uploads in der Stunde | wer mehr auf einmal hochlädt, muss warten, bis eins fertig ist; dafür kann niemand allein die Schlange füllen | „Du hast schon die maximale Anzahl an Videos in Bearbeitung“ | Actions → **Ops inspect**, `too_many_active_jobs` | nur zusammen mit den AGB: Dort steht „bis zu 2 Videos auf einmal“ (`backend/terms_text.py`) |
| Eigene Spracherkennung: 8 Grafikkarten für Analysen | rund 2.000 Videos von 10 Minuten in der Stunde (gerechnet, nicht ausprobiert) | wer 2,5 Minuten auf eine wartet, bekommt Groq, und dessen 100 Anfragen sind schnell weg | Warnung im Dashboard (`ears_failed`) | Modal erlaubt im Starter-Tarif 10 zugleich, im Team-Tarif 50: dann `max_containers` in `backend/modal_ears.py` erhöhen |
| Speichern im Editor, alle Konten zusammen: 480 MB in der Minute (viermal `CLEO_SAVE_MB_PER_MIN`) | 170 Leute, die zur selben Zeit Videos von 10 Minuten schneiden (gerechnet, nicht ausprobiert) | das Speichern kommt ein paar Sekunden später, verloren geht nichts | Actions → **Ops inspect**, „ceilings“, `saves` | Postgres-Volume vergrößern, dann den Wert verdoppeln |
| Anfragen von einer Adresse: 3000 in der Minute (`CLEO_MAX_REQUESTS_PER_MIN`) | 20 bis 30 Leute, die hinter derselben Adresse zur selben Zeit schneiden (eine Schule, eine Firma) | wer angemeldet ist, merkt nichts: Jeder darf dann für sich noch einmal so viel | dort, `requests` | nichts |
| Unser Server | 3 bis 4 Leute, die zur selben Zeit schneiden: Nach einem Schnitt macht er die Vorschau neu, zwei zugleich, je etwa 7 Sekunden für 10 Minuten Video (er kopiert sie aus der vorigen; passt die nicht, rechnet er sie ganz: eine halbe Minute). Die erste Vorschau macht die Analyse auf Modal, und wer nichts schneidet, braucht keine weitere | die neue Vorschau kommt später, gespeichert ist alles; der Export wartet nicht auf sie | Railway → Metrics | `CLEO_REBUILD_WORKERS` (2) erhöhen, wenn Kerne frei sind; danach die Vorschauen auf Modal rechnen lassen |

Vor dem Verkauf außerdem: Vercel auf „Pro“ (der freie Tarif erlaubt kein
Geschäft), Resend auf „Pro“ (frei: 100 Mails am Tag, und ohne Vertragsmail
startet kein Tarif), bei Anthropic automatisches Aufladen an und kein
niedriges Monatslimit (2 Cent je 10 Minuten).

## KI-Modell wechseln (Kosten, Abkündigung)

Welche Modelle die Analyse nutzt, steht oben in `backend/llm.py`
(`_MODEL…`), ihre Preise in `backend/costs.py` (`RATES`). Bevor sich
dort etwas ändert, vergleichen: GitHub → Actions → **Compare AI models**
→ Run workflow. Der Lauf nimmt erfundene Texte mit bekannten Fehlern und
zeigt je Modell eine Zeile (`.github/scripts/llm_compare.py`):

- `commands`: wie viele gesprochene Befehle („Cleo cut“) die Analyse
  danach findet, sauber verstanden (`clean`), bekannt verhört
  (`listed`) und neu verhört (`novel`). `false` und `speech rewritten`
  sind Schäden: Befehle, die niemand gesagt hat, und umgeschriebene
  Sprache. Die erste Zeile zeigt die Analyse ganz ohne KI. Steht hinten
  `llm_unplaced:command_fix`, hat das Modell Wörter genannt, die so
  nicht im Text stehen; diese Vorschläge zählen nicht.
- `long`: dasselbe bei Aufnahmen von 15 bis 20 Minuten, in Teilen (so
  läuft es) und in einem Stück.
- `cleanup`: wie viele eingebaute Fehler in den Untertiteln danach weg
  sind, und wie viele richtige Stellen andere Wörter bekommen haben.
- `hooks`, `social`: ob die Antworten die Regeln halten, und die Texte
  zum Lesen.

`as it is` ist, was gerade läuft. Lehnt ein neueres Modell einen Text ab
(`refused`), fragt die Analyse das ältere (`_SETTINGS`, `instead`).

Dahinter stehen Aufrufe, Fehler, Dauer und Kosten. Ein Modell wird nur
gewechselt, wenn es bei `commands` und `cleanup` mindestens so viel
findet wie das heutige und nicht mehr Schaden macht. Ein Lauf kostet
etwa 1 $ bei Anthropic, bei `max_usd` hört er auf.

## Pakete anheben

Server, Modal und Tests installieren genau die Versionen aus
`backend/requirements.lock`, mit Prüfsumme (die Bibliotheken der
Grafikkarte: `backend/requirements-gpu.lock`). Von selbst wird nichts mehr
neuer. Was wir brauchen, steht weiter in `backend/requirements.txt` und
`backend/requirements-gpu.txt`.

1. Ein Befehl: `scripts/lock-packages.sh pillow` hebt dieses Paket an,
   `scripts/lock-packages.sh --all` alle (nur auf Versionen, die seit
   einer Woche draußen sind). Steht eine Version in `requirements.txt`
   fest (`==`), dort ändern und den Befehl ohne Namen starten.
2. Ein Testlauf: Pull Request öffnen, der Workflow **Backend** testet mit
   den neuen Versionen. Ist er grün, mergen: Railway und Modal bauen neu.

`--all` etwa alle drei Monate, sonst nur, wenn **Package watch** etwas
meldet. Mit `--all` auch Node anheben, das die Untertitel zeichnet
(`NODE_VERSION` und `NODE_SHA256` in `backend/modal_render.py`): das prüft
**Package watch** nicht. Für die Website: Version in `web/package.json`
ändern, in `web/` `npm install`, der Workflow **Web** testet.

## Was kosten die Checks?

**GitHub Actions**: Für öffentliche Repos sind Standard-Runner
kostenlos und unbegrenzt. Zur Einordnung: Uptime sind geplant 144
Runs/Tag à unter 1 Min (GitHub führt davon nur 2 bis 4 aus), Ops watch
geplant 4 Runs/Tag mit 2 Jobs à 1 bis 4 Min. **Falls das
Repo je privat wird**: Uptime allein wären ca. 4.300 abgerechnete
Minuten/Monat, mehr als die 2.000 Freiminuten von GitHub Free. Dann den
Cron auf `*/30` stellen oder Uptime deaktivieren.

**Modal-Probe** (Modal-Listenpreise, keine Region, nicht
„non-preemptible“, beides nutzt `modal_render.py` nicht): Der Aufruf
belegt einen Container mit der Reservierung der Funktion, also 8 Cores
und 8 GiB:

- 8 × 0,0000131 $/Core·s + 8 × 0,00000222 $/GiB·s = **0,000123 $/s**
  (≈ 0,44 $/h)
- Start + Abbruch dauern ca. 5 bis 15 s → **0,001 bis 0,002 $**
- Modal rechnet danach noch das Idle-Fenster bis zum Herunterfahren ab
  (Standard 60 s, `modal_render.py` setzt kein `scaledown_window`) →
  im ungünstigsten Fall ≈ 75 s ≈ **0,009 $ pro Probe**
- 4 Probes/Tag ≈ 120/Monat → **höchstens ≈ 1,10 $/Monat**, meist
  weniger (läuft gerade ein warmer Container, wird der wiederverwendet).
  Das zählt gegen das Modal-Spend-Limit. Jeder manuelle Diagnose-Run
  kostet dasselbe.

**Kosten-Check und Uptime**: Nur ein paar HTTP-Requests (geplant 288
pro Tag gegen API und Vercel, 1 Admin-Request alle 6 h). Das ist
vernachlässigbar.

**Externer Monitor**: UptimeRobot (Gratis-Tarif: bis 50 Monitore,
5-Minuten-Intervall) kostet nichts. `/status` liest dafür höchstens
einmal pro Minute die Buchungen und Ereignisse der letzten 24 h aus der
Datenbank und fragt höchstens einmal pro Stunde die Modell-Liste von
Anthropic und Groq ab (kostenlos, ohne Audio- oder Token-Verbrauch).
