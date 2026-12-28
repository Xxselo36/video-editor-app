# Cleo Deploy Guide — Phase 4

Target stack:
- **Backend** → Railway (Docker, persistent volume, ~$5-10/Mo)
- **Frontend** → Vercel (Next.js, free hobby tier)
- **Domain** → Cloudflare Registrar (~$10/Jahr)
- **DNS** → Cloudflare

You do the clicking, I help when you hit issues. Stop at any step and ask.

---

## 0. Vorbereitung: Code auf GitHub pushen

Aktuell sind `web/`, `backend/`, `.dockerignore` und ~20 modifizierte
Files **uncommitted**. Railway zieht direkt aus GitHub — also erst pushen.

In deinem Terminal:

```bash
cd /Users/selimalcibuga/video-editor-app

# 1) nuitka-crash-report.xml ist kein Repo-Inhalt — gitignoren
echo "nuitka-crash-report.xml" >> .gitignore
git rm --cached nuitka-crash-report.xml 2>/dev/null || true

# 2) Alles inszenieren (web/, backend/, modifizierte src/, plugins/, etc.)
git add -A

# 3) Commit
git commit -m "Web app phase 2-4: Next.js frontend + FastAPI backend + LLM layer"

# 4) Pushen
git push origin main
```

→ **Sag mir Bescheid wenn `git push` durch ist** oder Errors kommen.

---

## 1. Domain registrieren (Cloudflare Registrar)

**Empfehlung**: `cleo.video` (~$25/Jahr) ist on-brand. Alternativen falls
vergeben:

| Domain | Cost/Jahr | Vibe |
|---|---|---|
| **cleo.video** | ~$25 | Direkt, beschreibt das Tool |
| **cleo.app** | ~$15 | Premium, modern |
| **usecleo.com** | ~$10 | Safe fallback, sprechfreundlich |
| **trycleo.com** | ~$10 | Marketing-ready ("Try Cleo") |
| **hellocleo.com** | ~$10 | Friendly vibe |

**Schritte:**
1. Account auf https://dash.cloudflare.com/ — wenn nicht schon vorhanden
2. Im Dashboard links: **Registrar** → **Register Domain**
3. Such-Feld: dein Wunschname (z.B. `cleo`) → Cloudflare zeigt verfügbare
   TLDs an mit Preisen
4. Pick deinen → **Add to cart** → Checkout (Kreditkarte/PayPal)
5. Nach Kauf: Domain steht unter "Websites" im Dashboard

→ **Sag mir welche Domain du gekauft hast** — ich konfiguriere DNS + CORS.

---

## 2. Backend auf Railway deployen

### 2.1 Account + Projekt anlegen

1. https://railway.com/ → **Login with GitHub** (gleicher Account wie Repo)
2. Im Dashboard: **+ New Project** → **Deploy from GitHub repo**
3. Repo wählen: `Xxselo36/video-editor-app`
4. Railway detected den Dockerfile in `backend/Dockerfile` →
   bestätigt das Service-Setup

### 2.2 Service-Settings

In Railway → dein Projekt → Service "video-editor-app":

**Tab "Settings":**

- **Watch Paths**: `backend/**`, `src/**`, `plugins/**`
  (Re-Deploy nur wenn diese Files sich ändern, spart Bandwidth)
- **Root Directory**: `/` (Repo root — Dockerfile baut von dort)
- **Dockerfile Path**: `backend/Dockerfile`
- **Start Command**: leer lassen (Dockerfile's CMD reicht)
- **Healthcheck Path**: `/health`
- **Healthcheck Timeout**: 300 (Whisper-Modell-Download dauert beim Boot)
- **Restart Policy**: `Always` (Railway-Default ist "On Failure" mit
  max. 10 Versuchen — danach bleibt der Service tot, bis jemand von Hand
  neu deployt; mit Postgres siehe 8.2 "Sicherung gegen Split-Brain")

**Tab "Variables"** (Env-Vars):

```
ANTHROPIC_API_KEY = <dein neuer Anthropic-Key>
CLEO_CACHE_DIR    = /data/cache
CLEO_ALLOWED_ORIGINS = https://cleocuts.com,https://www.cleocuts.com
PYTHONUNBUFFERED  = 1
```

> **Wichtig:** der Anthropic-Key im Chat ist geleakt — auf
> https://console.anthropic.com/settings/keys den alten löschen, neuen
> erstellen, hier eintragen.

**Tab "Volumes":**

- **+ New Volume**
- Mount Path: `/data`
- Size: 10 GB (skaliert später)

### 2.3 Deploy starten

- Settings → **Deploy** → grüner Button
- Erster Build dauert **8-15 min** (torch + opencv runterladen)
- Logs unter "Deployments" beobachten — bei "Application startup
  complete" ist's online

### 2.4 Public Domain holen

- Service → **Settings → Networking → Generate Domain**
- Du kriegst eine URL wie `cleo-production-xxxx.up.railway.app`
- Test: `curl https://<railway-url>/health` → sollte `{"status":"ok"}`
  zurückgeben

→ **Sag mir die Railway-URL** — ich passe Frontend-Config an.

---

## 3. Frontend auf Vercel deployen

### 3.1 Account + Projekt

1. https://vercel.com/ → **Login with GitHub**
2. **Add New → Project** → Repo `Xxselo36/video-editor-app`
3. **Configure Project:**
   - **Framework Preset**: Next.js (auto-detected)
   - **Root Directory**: `web`  ← wichtig! das Repo hat Multi-Apps
   - **Build Command**: leer lassen (Vercel detected)
   - **Output Directory**: leer lassen

### 3.2 Environment Variable

Bei "Environment Variables":

```
NEXT_PUBLIC_BACKEND_URL = https://<deine-railway-url>
```

(z.B. `https://cleo-production-xxxx.up.railway.app` — die URL aus
Schritt 2.4)

Optional, der Editor-Schalter `NEXT_PUBLIC_EDITOR_V2` (wirkt erst nach
einem neuen Build/Deploy):

| Wert | Wirkung |
|---|---|
| nicht gesetzt oder `1` (Default) | alle bekommen den neuen Editor (v2); `?editor=v1` schaltet den Tab zurück, in dem man es öffnet |
| `optin` | alle bekommen den alten Editor (v1); `?editor=v2` schaltet den Tab auf v2, in dem man es öffnet |
| `off` | alle bekommen v1, `?editor=` wirkt nicht (Notbremse) |

Empfohlen, sobald Uploads über R2 laufen: `R2_ACCOUNT_ID`, derselbe Wert
wie auf Railway (Cloudflare Account ID, 32 Zeichen). Damit erlaubt die
Website dem Browser nur noch unseren eigenen Speicher, ohne sie jeden bei
Cloudflare (sonst ändert sich nichts). Sie wirkt erst nach einem neuen
Deploy. Danach einmal ein Video hochladen: Bleibt der Upload stehen, ist es
die falsche ID (die „Zone ID“ einer Domain sieht genauso aus). Dann die
Variable löschen und neu deployen. Für Previews mit einem anderen
Cloudflare-Konto die Variable nur bei „Production“ eintragen.

### 3.3 Deploy

- **Deploy**-Button
- Dauert ~1-2 min
- Test: `https://<projekt>.vercel.app` öffnen → siehst Cleo-Landing
- Probier mal: kleiner Upload → Backend muss antworten

→ Wenn der Test funktioniert, weiter zu DNS.

---

## 4. Domain auf Vercel + Railway zeigen lassen

### 4.1 Vercel-Custom-Domain (Frontend)

1. Vercel → Projekt → **Settings → Domains**
2. **Add** → `cleo.video` (oder dein Domain-Name) → **Add**
3. Vercel zeigt dir DNS-Records die du eintragen musst (typisch
   ein A-Record auf 76.76.21.21 + AAAA auf 2606:4700::6810:1521 oder
   ein CNAME bei Subdomain).

### 4.2 Railway-Custom-Domain (Backend)

1. Railway → Service → **Settings → Networking → Custom Domain**
2. **+ Custom Domain** → `api.cleo.video` (Subdomain für Backend)
3. Railway zeigt dir den CNAME-Wert (z.B.
   `cleo-production-xxxx.up.railway.app`)

### 4.3 DNS-Records in Cloudflare setzen

1. Cloudflare Dashboard → deine Domain → **DNS → Records**
2. Records hinzufügen:

```
Type  | Name | Target                          | Proxy
------|------|---------------------------------|-------
CNAME | @    | cname.vercel-dns.com            | OFF
CNAME | www  | cname.vercel-dns.com            | OFF
CNAME | api  | <railway-target-aus-4.2>        | OFF
```

> **Proxy OFF** wichtig: sonst zickt's bei TLS-Cert-Ausstellung. Kannst
> du später (nach grünem Cert) auf "Proxied" stellen für Caching/DDoS.

### 4.4 Auf Cert + Propagation warten

- Vercel-Domain: ~5 min, dann grüner Haken
- Railway-Domain: ~5 min, dann grüner Haken
- Test: `curl https://api.cleo.video/health` → `{"status":"ok"}`
- Test: `https://cleo.video` → Cleo-Landing

→ **Sag mir wenn beide grün sind**, ich update die Frontend-Env-Var
auf die finale Domain.

---

## 5. Frontend-Env auf Custom-Domain umstellen

1. Vercel → Projekt → **Settings → Environment Variables**
2. `NEXT_PUBLIC_BACKEND_URL` → bearbeiten → `https://api.cleo.video`
3. **Redeployments → Redeploy** (Latest Deployment → 3-dot-menu)

---

## 6. End-to-End-Test

iPhone Safari → `https://cleo.video` → fertig:
- Sicheres HTTPS (Schloss-Symbol)
- Upload-Flow durchspielen
- Download-Outputs

---

## Häufige Probleme

| Symptom | Lösung |
|---|---|
| Railway Build OOM (Out-of-memory) | Service → Settings → Resources → RAM auf 4 GB |
| Whisper lädt ewig beim ersten Job | Normal — Modell wird gecacht, danach schnell |
| CORS-Error im Browser | `CLEO_ALLOWED_ORIGINS` enthält deine Vercel-Domain? |
| Vercel-Build "next.js not found" | Root-Directory war nicht `web/` |
| `cleo.video` lädt nicht | DNS-Propagation kann bis 30 min dauern |

---

## Kosten-Schätzung

| Posten | Cost/Monat |
|---|---|
| Railway Backend (1 GB RAM, 1 vCPU, 10 GB volume) | ~$8-12 |
| Vercel Hobby | $0 |
| Cloudflare Domain | ~$1 (jährlich abgerechnet) |
| Cloudflare DNS | $0 |
| Anthropic API (~100 Videos zu 10 Minuten) | ~$3 |
| **Total** | **~$10-15** |

Für **Test-Phase mit <50 Usern** völlig safe.

---

## 7. Accounts (Clerk) + Abos (Stripe Managed Payments) — Backend-Env-Vars

Alles ist **aus**, solange die Variablen fehlen — dann läuft das Backend
exakt wie bisher (anonym, Job-ID reicht). Vier Schalter, jeder setzt den
vorherigen voraus:

| Schalter | Backend (Railway) | Wirkung |
|---|---|---|
| **AUTH** | `CLERK_ISSUER` | Clerk-Login Pflicht, Jobs gehören einem Account |
| **Geschlossene Beta** | `CLEO_ACCESS_GATE`, `CLEO_OWNER_EMAILS`, `CLEO_COST_GUARD` (7.5) | nur freigegebene Konten verarbeiten Videos, der Owner ohne Grenzen, Kostenbremse pro Konto — Reihenfolge 7.7, Rollback 7.8 |
| **BILLING** | AUTH + `STRIPE_SECRET_KEY` (den Rest legt das Backend an, 7.2) und der Start im Dashboard (7.9): vorher nur für den Inhaber und die Tester | Bestellen, Bezahlen, Tarif wechseln, Kündigen, Widerrufen, Minuten-Anzeige — niemand wird blockiert. Was der Verkauf dazu braucht: 7.9 |
| **ENFORCE** | `CLEO_BILLING_ENFORCE=1` | Upload nur mit aktivem Abo + genug Minuten (402) |
| **Comp** | `CLEO_COMP_USERS` | diese Accounts bekommen Studio gratis |

### 7.1 Reihenfolge beim Einschalten

Mit Phase 2 (geschlossene Beta) gilt die Reihenfolge in **7.7**; sie
enthält die Schritte 0-2 hier. Billing (Schritte 3-6) kommt erst in
Phase 3.

0. **Clerk-Production-Instanz fertig:** Domain in Clerk angelegt, die
   DNS-Records (siehe 7.2) in Cloudflare gesetzt und in Clerk als
   verifiziert angezeigt. Sonst lädt Clerk ab Schritt 1 nicht, und
   `/app` zeigt allen nach ~15 s nur "Couldn't load sign-in" / "Die
   Anmeldung konnte nicht geladen werden" — der Editor ist dann für
   alle weg.
1. **Frontend** mit Clerk-Keys deployen (`NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY`
   **und** `CLERK_SECRET_KEY` auf Vercel — immer beide zusammen), dann
   **Redeploy** (`NEXT_PUBLIC_*` wird beim Build eingebacken). **Ab jetzt
   ist Login für `/app` Pflicht** — das entscheidet das Frontend allein,
   egal was das Backend macht. Das Backend ignoriert die Tokens noch.
2. **Backend** `CLERK_ISSUER` setzen → das Backend verlangt Login und
   ordnet Jobs Accounts zu. Beta-Projekte (ohne Besitzer) übernimmt der
   erste eingeloggte User, der sie öffnet. `/app/edit/…`-Links
   funktionieren danach nur noch für den Besitzer.
3. **Backend:** alles für den Verkauf (7.9, Schritte 1 bis 6): Billing ist
   an, aber nur für dich und die Tester. Die Billing-UI (Preise,
   Konto-Seite, Minuten) ist seit Schritt 1 im Frontend und folgt
   `GET /billing/config` und `GET /me` von selbst.
4. **Frontend** `NEXT_PUBLIC_BILLING_ENABLED=1` auf Vercel + Redeploy,
   nicht weglassen: Erst damit beschreiben die
   Nutzungsbedingungen (§§ 8-10) Tarife, Kündigung und Widerruf und die
   Datenschutzerklärung die Zahlungen über Stripe, und die Landing-Page
   verlinkt die Preise. Ohne die Variable sagt die Website überall
   „geschlossene Beta“ und „noch keine Tarife“ (`CLOSED_BETA` in
   `web/src/lib/auth.ts`).
5. **Direkt danach im Dashboard den Verkauf starten** (7.9, Schritt 7).
6. Erst wenn Bestellung, Vertragsmail und Webhook getestet sind:
   `CLEO_BILLING_ENFORCE=1`.

Umgekehrte Reihenfolge = User bekommen 401/402 ohne UI dafür.

### 7.1b Ausschalten / Rollback

**Nur, solange niemand einen Vertrag hat.** Danach müssen Kündigen und
Widerrufen immer gehen; zum Anhalten des Verkaufs ist dann der Schalter
im Dashboard da (7.9).

Genau andersherum, damit niemand 401 ohne Login-UI bekommt:

0. Mit Phase 2 zuerst `CLEO_ACCESS_GATE` und `CLEO_COST_GUARD` auf
   `off` (7.8): das Gate auf `on` ohne `CLERK_ISSUER` sperrt jede
   Verarbeitung.
1. `CLEO_BILLING_ENFORCE` entfernen (niemand wird mehr blockiert).
2. **Backend** `CLERK_ISSUER` entfernen → Backend wieder anonym (Job-ID
   reicht, wie in der Beta).
3. **Frontend** `NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY` + `CLERK_SECRET_KEY`
   (und ggf. `NEXT_PUBLIC_BILLING_ENABLED`) auf Vercel entfernen →
   Redeploy.

Was dabei mit den Projektlisten passiert: Mit Accounts liegen die
Listen im Browser pro User (`cleo-library-v1:<user-id>` usw.). Nach dem
Ausschalten führt die Web-App sie beim ersten Laden wieder in die
anonyme Liste des Geräts zusammen — auf einem geteilten Gerät sieht
man dann (wie in der Beta) alle Projekte, die dort je angelegt wurden.
Die Server-Liste (`GET /jobs`) gibt es ohne Accounts nicht; Projekte,
die nur auf einem anderen Gerät angelegt wurden, tauchen also nicht
auf. Abos und Minuten bleiben in der DB und gelten wieder, sobald
Accounts wieder an sind.

Geht der Code auf eine Version von vor Ende Dezember 2026 zurück und sind
schon Verträge verkauft, lass gleich danach diese Zeile einmal in der
Datenbank laufen, sonst hängt die alte Version an Mails fest, die längst
raus sind, und schickt keine neue mehr:
`UPDATE mails SET next_at = NULL WHERE state IN ('accepted', 'returned');`

### 7.2 Variablen

**Clerk (Backend)**

```
CLERK_ISSUER             = https://clerk.cleocuts.com
                           (Clerk Dashboard → API Keys → "Frontend API URL";
                            Dev-Instanz: https://<slug>.clerk.accounts.dev)
CLERK_AUTHORIZED_PARTIES = https://cleocuts.com,https://www.cleocuts.com
                           (Origins der Web-App; das ist auch der Default,
                            außerhalb der Produktion dazu
                            http://localhost:3000. LAN-Handy-Test:
                            http://192.168.x.y:3000 ergänzen)
CLERK_JWT_KEY            = empfohlen für Production: PEM-Public-Key
                           (Dashboard → API Keys → "JWT public key"). Dann
                           prüft das Backend Tokens ohne Netz. Ohne: Keys
                           per JWKS von Clerk (5 min gecacht) — ist Clerk
                           beim Start nicht erreichbar, schlägt Login fehl.
CLERK_SECRET_KEY         = sk_live_… — die E-Mail-Adresse der User (Clerk
                           Backend API; Session-Tokens enthalten keine).
                           Nötig für E-Mail-Einträge in CLEO_COMP_USERS /
                           CLEO_BILLING_TESTERS (ohne passen nur Clerk-IDs;
                           Log-Warnung beim Start) und vorbelegt im Checkout.
                           Damit löscht auch „Konto löschen“ im Dashboard
                           das Konto bei Clerk.
CLEO_MEDIA_SECRET        = empfohlen: langer Zufallswert (openssl rand -hex 32)
                           für die ?t=-Tokens der Video-, Bild- und
                           Download-Adressen. Ohne:
                           wird einmal erzeugt und in der DB gespeichert.
CLEO_ADMIN_TOKEN         = wie bisher; mit AUTH an zusätzlich der
                           Service-Zugang (Header X-Admin-Token: sieht alle
                           Jobs, kein Minutenlimit, darf _cost_test setzen)
```

> **Cost-Test:** `.github/scripts/cost_test.py` schickt `X-Admin-Token`
> bisher nur an `/admin/costs`. Mit AUTH an muss er ihn an **alle**
> Requests hängen, sonst 401.

Production-Clerk braucht DNS-Records in Cloudflare (**DNS only**, graue
Wolke): `clerk` + `accounts` (CNAME) und die Mail-CNAMEs `clkmail`,
`clk._domainkey`, `clk2._domainkey` — Werte zeigt Clerk an.

**Stripe (Backend)** — Mit *Managed Payments* wickelt Sold through
Link, LLC ("Link", eine Stripe-Firma) den Verkauf als Merchant of Record
in eigenem Namen ab, als unser verdeckter Vertreter, nicht als Verkäufer
(SMP Terms §§ 2.1(a), 4(e)): Link kassiert und, in den Ländern, die
Stripe für die Steuer abdeckt, berechnet und führt es die Umsatzsteuer
ab und schickt die Rechnungen (Absender "Link"). Für das Produkt und
das Verbraucherrecht bleiben wir verantwortlich. Nie "Verkäufer ist
Stripe/Link" schreiben (Support, FAQ, Impressum).

**Nur der Schlüssel ist nötig.** In Produktion richtet das Backend mit
`STRIPE_SECRET_KEY` allein den Rest selbst ein (`backend/stripe_setup.py`,
binnen einer Minute nach dem Start): drei Produkte mit Preis (EUR,
monatlich, Steuer inklusive; Beträge `PLAN_CENTS` in
`backend/accounts.py`), den Webhook mit allen 18 Events und das
Kundenportal. Danach ruft es zur Probe eine Bezahlseite ab und schließt
sie wieder. Was dabei noch fehlt, steht im Dashboard. Das Signing Secret
liegt mit dem Schlüssel verschlüsselt in der Datenbank.
`STRIPE_WEBHOOK_SECRET` und `STRIPE_PRICE_…` braucht nur, wer sie von Hand
anlegen will: Was gesetzt ist, legt das Backend nicht an.

**Den Schlüssel tauschen** (er war irgendwo zu sehen, oder du willst andere
Rechte): in Stripe einen neuen anlegen, in Railway eintragen, danach den
alten löschen. Der neue findet die Preise wieder und bekommt einen eigenen
Webhook. Bis das fertig ist, meist eine Minute, ruht nur der Verkauf:
Kündigen, Widerrufen und die Verträge gehen weiter, was dafür bei Stripe zu
tun ist, wird nachgeholt. Der Schlüssel muss aus demselben Stripe-Konto
sein. Bevor das Backend mit einem neuen etwas tut, fragt es nach einem
unserer Verträge; kennt das Konto keinen, steht im Dashboard `stripe_other`,
und es passiert dort nichts.

**Danach sieht es jede Stunde nach dem Rechten:** Fehlt der Webhook oder hat
Stripe ihn abgeschaltet, wird er neu angelegt oder wieder eingeschaltet, und
Erstattungen und Rückbuchungen, von denen es nichts gehört hat, werden
nachgeholt. Lehnt Stripe die Bezahlseite einer Bestellung ab (Managed
Payments aus, AGB-Link weg), steht der Verkauf binnen einer Minute still und
geht von selbst weiter, wenn es wieder stimmt. Du bekommst dazu einen Fall
(`stripe_broken`, OPERATIONS.md) und eine Mail.

```
STRIPE_SECRET_KEY            = sk_live_… (Developers → API keys → Secret key)
                               oder besser ein Restricted Key rk_live_…
                               mit diesen Rechten. Schreiben: Checkout
                               Sessions, Subscriptions, Invoices,
                               Refunds, Customer portal (Sitzungen und
                               Konfiguration), Products, Prices, Webhook
                               Endpoints. Lesen: Customers,
                               Invoice Payments, Payment Intents,
                               Charges, Events. Fehlt etwas, was zum
                               Verkaufen, Beenden oder Erstatten nötig
                               ist, startet der Verkauf nicht
                               (`stripe_rights`); fehlt die
                               Portal-Konfiguration, steht auf deiner
                               Liste `portal_open`. Ein Sandbox-Key
                               (sk_test_… / rk_test_…) schaltet den
                               Test-Modus ein (siehe unten).
STRIPE_WEBHOOK_SECRET        = optional: whsec_… — Signing Secret eines
                               Webhook-Ziels, das du selbst angelegt hast.
                               Beim Wechsel des Secrets (Stripe lässt das
                               alte bis zu 7 Tage gelten) beide, neues
                               zuerst: `whsec_neu,whsec_alt`; danach das
                               alte entfernen.
STRIPE_PRICE_STARTER         = optional: price_… (monatlicher EUR-Preis)
STRIPE_PRICE_PRO             = price_…
STRIPE_PRICE_STUDIO          = price_… (ist einer gesetzt, zählen nur die
                               gesetzten)
                               Neuer Preis (Preisänderung = in Stripe immer
                               ein neuer Preis): die neue ID VORNE anhängen,
                               die alte dahinter lassen:
                               `price_neu,price_alt` — verkauft wird die
                               erste, Bestandskunden des alten Preises
                               behalten ihren Plan. Einen Preis mit
                               Abonnenten nie einfach entfernen: deren Abos
                               gewähren dann keinen Plan mehr.
STRIPE_PORTAL_CONFIGURATION  = optional: bpc_… — eine eigene
                               Kundenportal-Konfiguration statt der
                               Standard-Einstellungen
CLEO_API_URL                 = optional, Default https://api.cleocuts.com:
                               dorthin schickt Stripe die Events. Außerhalb
                               der Produktion richtet das Backend Stripe nur
                               ein, wenn sie gesetzt ist
CLEO_BILLING_TESTERS         = user_2abc…,ich@example.com — dürfen kaufen,
                               bevor der Verkauf gestartet ist, und im
                               Test-Modus (wie CLEO_COMP_USERS: Clerk-IDs
                               oder E-Mails). Der Inhaber darf es immer
CLEO_APP_URL                 = https://cleocuts.com (nach dem Kauf:
                               /app/account?billing=success, „Zurück“ bei
                               Stripe: /pricing/order/<tarif>, zurück aus
                               dem Portal: /app/account). Auch die Links
                               in den Mails, der Widerrufsbelehrung und
                               den AGB beginnen damit
CLEO_BILLING_ENFORCE         = 1 → Uploads brauchen Abo + Minuten
CLEO_COMP_USERS              = user_2abc…,freund@example.com (Clerk-IDs
                               oder E-Mails → Studio gratis; E-Mails nur
                               mit CLERK_SECRET_KEY)
CLEO_PLAN_MINUTES_STARTER    = optional, Default 90 (Pro 240, Studio 630)
CLEO_MIN_CHARGE_SECONDS      = optional, Default 60: so viele Sekunden
                               kostet jeder Upload mindestens (0 = nur
                               seine Länge)
```

Die `LEMONSQUEEZY_*`-Variablen liest das Backend nicht mehr — auf
Railway löschen.

> **Keys nur in Railway eintragen** (Backend-Service → Variables). Nie in
> einen Chat, eine E-Mail, ein Ticket oder in den Code. Wer einen Key
> gesehen hat, der nicht hätte sehen sollen: in Stripe sofort "Roll key"
> und den neuen in Railway setzen.

**Test-Modus = Sandbox-Keys.** Ein Stripe-Key sieht immer nur einen
Modus. Mit dem Key einer Stripe-Sandbox (`sk_test_…`) läuft das
Backend im Test-Modus: nur Sandbox-Abos zählen, kaufen dürfen nur der
Inhaber und `CLEO_BILLING_TESTERS` / `CLEO_COMP_USERS` (alle anderen: 403)
— sonst bekäme jeder mit der öffentlichen Testkarte 4242 4242 4242 4242
einen Plan. Echte Abos sind in der Zeit unsichtbar, also nur vor dem Start
oder auf Staging. `GET /billing/config` zeigt `"test_mode": true`, das
Log beim Start `[billing] TEST MODE (sandbox key)`.

**Einmal in Stripe einrichten** (Live und Sandbox getrennt — jede
Einstellung gilt nur für den Modus, der gerade oben im Dashboard
gewählt ist):

0. **Bis Mitte Januar 2027: Lemon-Squeezy-Migration starten**
   (Lemon-Squeezy-Dashboard → Migration → "Start migration"; der Ablauf
   kann bis zu 8 Wochen dauern, LS verarbeitet ab 31. März 2027 nichts
   mehr, ohne Verlängerung). Darüber dieses Live-Stripe-Konto verbinden
   und das "Lemon Squeezy Migration Toolkit" im Live-Modus installieren,
   **bevor** der erste Live-Verkauf läuft: der 1,5 %-Aktionspreis (bis
   1. Dez. 2027, plus die normalen Stripe-Gebühren) beginnt erst mit der
   Installation, vorher gelten 3,5 %. Ob ein Store ohne Verkäufe dafür
   zählt, sagt keine Seite — beim Support nachfragen. Die vom Hub in die
   Sandbox kopierten Produkte/Preise **nicht** als `STRIPE_PRICE_*`
   verwenden (ihr Steuerverhalten ist unbekannt); das Backend legt eigene
   an.
1. **Managed Payments aktivieren** (nur von Hand): Settings → Managed
   Payments → Bedingungen und Preise lesen → "Get started" → den
   Aktivierungsschritten folgen. Stripe prüft, ob das Konto passt
   (Firmensitz Deutschland ist unterstützt).
2. **Support-E-Mail** (nur von Hand) unter Settings → Business details
   (Stripe/Link leiten Kundenanfragen dorthin weiter und erwarten Antwort in
   48 h), und dort auch die Links zu **AGB** (`https://cleocuts.com/terms`)
   und Datenschutz. Ohne den AGB-Link lehnt Stripe unser Häkchen auf der
   Zahlungsseite ab, und niemand kann bestellen (sonst
   `CLEO_CHECKOUT_TERMS_BOX=0`). In den Einstellungen von Managed
   Payments die **automatische Freigabe von Erstattungen ausschalten**.
3. **Key** (Developers → API keys) in Railway eintragen → Billing ist an,
   den Rest legt das Backend an. Erst mit der Sandbox testen (7.9), dann
   Live. Vorher alte Lemon-Squeezy-Zeilen in der Tabelle `subscriptions`
   (IDs ohne `sub_`, rein numerisch) löschen oder auf `expired` setzen: das
   Backend liest sie nicht mehr bei Stripe nach, und eine als `active`
   gespeicherte LS-Zeile gewährt ihren Plan sonst unbegrenzt weiter.

**Von Hand statt vom Backend** (nur, wenn es sein muss):

- **Drei Produkte** anlegen: "CleoCuts Starter", "CleoCuts Pro",
  "CleoCuts Studio". Jedes Produkt braucht einen Steuer-Code, der in
  Stripe als *Eligible for Managed Payments* markiert ist: für alle
  drei `txcd_10105001` ("AIaaS – Cloud Based – Personal Use").
- **Je Produkt ein Preis:** monatlich, EUR, Steuerverhalten
  **"inklusive"** (`tax_behavior = inclusive`), weil die Seite "Preise
  inkl. MwSt." verspricht. Ohne diese Angabe schlägt Stripe die Steuer
  *oben drauf*. Das Steuerverhalten lässt sich **später nicht mehr
  ändern** — vor dem Anlegen prüfen. Mit jeder anderen Angabe verkauft
  das Backend den Plan nicht (`price_tax`, 7.9). Preis ändern = neuen Preis
  anlegen, seine ID vorne in `STRIPE_PRICE_<PLAN>` (siehe oben). Die
  `price_…`-IDs stehen beim Produkt unter "Pricing".
- **Webhook:** Workbench → Webhooks → "Create an event destination" →
  "Your account" → Payload-Format **Snapshot** (nicht "Thin") →
  API-Version **2026-11-18.endive** → URL
  `https://api.cleocuts.com/billing/webhook` → die 18 Events aus `EVENTS`
  in `backend/billing.py`. Das angezeigte Signing Secret (`whsec_…`) ist
  `STRIPE_WEBHOOK_SECRET`.

**Was die Events tun:** Die drei `charge.*`-Events beenden den Zugang, wenn
das Geld zurückgeht: voll erstattet oder Rückbuchung verloren → das Backend
kündigt das Abo sofort (eine Erstattung allein kündigt es in Stripe nicht);
Teil-Erstattung, gewonnene Rückbuchung → nichts; eröffnete Rückbuchung → nur
Log. **Das Kundenportal** prüft das Backend jede Stunde: kein Tarifwechsel
und keine Änderung der Rechnungsadresse im Portal, Kündigen zum Ende des
Monats, Karte ändern, Rechnungen ansehen. Der Tarif wird nur auf unserer
Seite gewechselt. (Kunden können ihr Abo außerdem bei Link verwalten.)

**Vor dem ersten Verkauf:**

- **Länder ohne Steuer-Abdeckung sperren lassen:** Managed Payments
  übernimmt die Steuer nur in den Ländern auf
  https://docs.stripe.com/payments/managed-payments/tax-compliance. In
  den anderen wäre sie **unsere** Pflicht. Darum dem Stripe-Support
  schreiben, er soll diese Länder sperren
  (https://support.stripe.com/questions/block-payments-from-tax-unsupported-countries).
  Kein EU-Land sperren, das ist verboten. Einmal im Monat die Zahlungen
  mit `withheld_tax` = 0 ansehen.
- Eine volle Erstattung über den Link-Support beendet das Abo bei Stripe
  nicht; das Backend beendet es selbst (`charge.refunded`).

**Lemon Squeezy (alt):**

- Migration Hub und 1,5 %-Aktionspreis: siehe **Schritt 0** oben — vor
  dem ersten Live-Verkauf, Start bis Mitte Januar 2027.
- **Vor dem 31. März 2027 die Daten exportieren** (Bestellungen,
  Kunden, Rechnungen): danach verarbeitet Lemon Squeezy nichts mehr.
- Die Lizenzen der SmartCut-Desktop-App (`src/license.py`) laufen
  weiter über Lemon Squeezy — eine getrennte Frage.

### 7.3 Betrieb

- **Billing braucht eine persistente DB.** Liegt die SQLite-DB auf `/tmp`
  (kein `/data`, kein `CLEO_JOB_DB`, kein Postgres), bleibt Billing aus —
  Log beim Start: `[billing] !!! BILLING DISABLED: the job DB is on /tmp …`,
  `GET /billing/config` meldet `"reason": "db_not_persistent"`. Mit
  Postgres (Abschnitt 8) ist das erfüllt.
- **Backup:** Abos lassen sich aus der Stripe-API neu aufbauen (der
  stündliche Abgleich ordnet sie über die signierten Metadaten wieder
  den Accounts zu), das
  Minuten-Ledger (`usage`-Tabelle) nicht → mit Postgres: nächtliches
  Backup nach R2 + Railway-Backups (Abschnitt 8.4); ohne:
  Railway-Volume-Backups für `/data/cleo_jobs.db` einschalten.
- **Verlorene Webhooks** (z.B. während eines Deploys): das Backend
  gleicht stündlich alle Abos mit der Stripe-API ab und beim Aufruf von
  `/me`, wenn ein Abo veraltet aussieht. Stripe wiederholt fehlgeschlagene
  Zustellungen selbst bis zu 3 Tage lang; notfalls im Stripe-Dashboard
  → Workbench → Webhooks → Event → "Resend".
- **R2:** Lifecycle-Regel auf `uploads/` (9 Tage, 10.2) für hochgeladene,
  aber nie gestartete Dateien. Keys sind jetzt `uploads/<user-id>/…`.
- Minuten werden **einmal beim Upload** abgebucht (Länge per ffprobe,
  sekundengenau, aber mindestens eine Minute, `CLEO_MIN_CHARGE_SECONDS`),
  nach der Analyse nachberechnet, wenn das Video länger war (auch wenn
  die Analyse danach scheitert, z.B. "No speech detected"), und nur bei
  Serverfehlern (voller Speicher, Neustart, ffmpeg) erstattet. Mit `CLEO_BILLING_ENFORCE` wird nie mehr analysiert
  als abgebucht (+5 s): die Länge im Datei-Header kann gefälscht sein.
  Exporte kosten nie Minuten, dafür ist ihre Zahl pro Video begrenzt
  (Abschnitt 13). Ein Downgrade ändert die Aufbewahrung bestehender
  Projekte nicht. Mit der Speicherregel (Abschnitt 14) ist die Aufbewahrung
  in allen Plänen gleich.
- **Käufe ohne unseren Checkout** (Payment Links, im Dashboard angelegte
  Abos) werden keinem Account zugeordnet: die User-ID in den Metadaten
  muss vom Backend signiert sein. Kauft jemand trotzdem so, im
  Stripe-Dashboard erstatten.
- **Status-Wörter:** Stripe sagt z.B. `canceled`, `trialing`,
  `incomplete`; das Backend speichert die Wörter, die die Web-App kennt
  (`expired`, `on_trial`, `unpaid` …, siehe `_sub_status` in
  `backend/billing.py`). Ein zum Periodenende gekündigtes Abo heißt bei
  Stripe weiter `active`, bei uns `cancelled` mit Enddatum.
- **Kündigungen, Widerrufe, Erstattungen** laufen über unsere eigenen
  Seiten und von selbst; was eine Entscheidung braucht, steht auf der
  Vertragsliste im Dashboard. Was die Einträge heißen und was dann zu tun
  ist: OPERATIONS.md, „Verkauf und Verträge“. Im Stripe-Dashboard nichts
  mehr von Hand kündigen, erstatten oder wechseln: das Backend merkt es
  zwar, aber dann stimmt der Anteil nicht, oder der Kunde bekommt die
  falsche Mail.
- **Eine Minute, eine Schleife:** Was nicht gleich klappt (Stripe oder der
  Maildienst antwortet nicht), wiederholt das Backend jede Minute, nur im
  Leader und dort für sich: das Aufräumen und das nächtliche Backup halten
  es nicht auf. Ein Neustart verliert nichts, denn alles steht vorher in der
  Datenbank. Die Grenzen je Absender für die öffentlichen Formulare zählen
  im Speicher und beginnen nach einem Neustart neu.
- **Was bleibt:** Bestellungen, Verträge, Erklärungen, Erstattungen, Mails
  und PDFs löscht noch kein Code, auch nicht, wenn ein Konto gelöscht
  wird. Wie lange sie bleiben dürfen, ist offen.

### 7.4 Neue Endpoints (Kurzüberblick)

| Endpoint | Zweck |
|---|---|
| `GET /me` | User, Plan, Abo, Minuten, `media_token` (AUTH aus: `{"auth_enabled": false}`) |
| `POST /me/delete` | das eigene Konto löschen, auch ohne Billing (OPERATIONS.md „Ein Konto löschen“). Läuft ein Tarif, erst 409 `plan_running`, mit `"end_plan": true` endet er mit |
| `GET /jobs` | alle Projekte des Users, neueste zuerst (intern in Seiten à 200 gelesen; AUTH aus: 404 `not_available`) |
| `GET /billing/config` | öffentlich: Billing an?, Pläne + Preise |
| `GET /billing/order?plan=`, `POST /billing/orders` | die Bestellseite (alle Sätze vom Server) und der Klick darauf → Adresse von Stripes Zahlungsseite |
| `GET /billing/orders/current`, `POST /billing/orders/pay` | die offene Bestellung (fragt Stripe) und noch einmal ihre Zahlungsseite |
| `GET /billing/orders/{id}/contract.pdf`, `POST …/saved` | der Vertrag als PDF; „ganz gespeichert“ schaltet frei, falls die Mail nicht rausgeht |
| `GET /billing/change?plan=`, `POST /billing/change` | Tarif wechseln: Seite mit den Beträgen von heute, dann der Klick |
| `POST /contract/cancel`, `POST /contract/withdraw`, `GET /contract/receipt?t=` | kündigen und widerrufen, auch ohne Anmeldung; die Bestätigung als PDF |
| `GET /billing/terms`, `GET /billing/documents/terms.pdf`, `…/withdrawal.pdf` | AGB und Widerrufsbelehrung mit Formular; 404, solange nicht verkauft wird (7.9) |
| `GET /admin/contracts`, `POST /admin/contracts/act`, `…/enter` | die Vertragsliste, ihre Knöpfe, eine Erklärung per Brief oder Mail eintragen |
| `POST /admin/credits/minutes`, `…/export`, `POST /admin/accounts/delete` | Minuten oder einen Export gutschreiben, ein Konto löschen (das auch ohne Billing) |
| `POST /billing/checkout` | alt: antwortet nur noch 409 `order_required` |
| `GET /billing/portal` | frische Stripe-Kundenportal-URL (502 `bad_gateway`, wenn Stripe nicht antwortet) |
| `POST /billing/webhook` | Stripe (Header `Stripe-Signature`: HMAC mit Zeitstempel, max. 5 min alt) |

Entfernt: `/uploads/multipart/*` und `/jobs/{id}/source-video` (vom
Frontend nie benutzt).

### 7.5 Geschlossene Beta (Phase 2): die Schalter

Phase 2 macht aus der offenen Beta eine geschlossene: Videos verarbeiten
nur noch freigegebene Konten, du (der Owner) ohne Grenzen, und eine
Kostenbremse pro Konto plus eine globale Notbremse schützen das Budget.
**Jeder neue Schalter steht auf "aus"**: ohne die Variablen unten läuft
die Produktion exakt wie heute (anonym, Tagesdeckel 25 USD). Alle werden
bei jeder Anfrage gelesen — Variable auf Railway ändern, neu deployen,
fertig.

| Variable (Railway → Backend-Service) | Standard | Wirkung |
|---|---|---|
| `CLEO_ACCESS_GATE` | `off` | `off`: wie heute. `shadow`: angemeldete Uploads zählen Minuten, **niemand** wird abgewiesen; was `on` ablehnen würde, zählt das Dashboard (Warnung `shadow_refusals`). Die drei Exporte pro Video zeigt die App auch hier schon und bietet danach keinen weiteren an (so steht es ab dem Einschalten der Konten in den Nutzungsbedingungen, § 8); nur der Server lehnt noch keinen ab. `on`: Upload, Export und Nachtranskription nur mit Anmeldung **und** Owner, Abo oder aktiver Beta-Freigabe; die Minuten gelten. Ohne Anmeldung 401, angemeldet ohne Freigabe 403 `no_access`, Minuten leer 402 `quota_exceeded`, ein Video schon dreimal exportiert 409 `export_limit` (`CLEO_EXPORTS_PER_VIDEO`, Abschnitt 13). Ansehen, Bearbeiten und Herunterladen fertiger Videos bleiben für alle Besitzer offen. Ein Tippfehler (ein Wert, den das Backend nicht kennt) zählt als `on` — im Zweifel zu —, und `/status` meldet `access_config` (`gate_invalid`); `0`/`false`/`no` gelten als `off`, `1`/`true`/`yes` als `on` |
| `CLEO_OWNER_EMAILS` | leer | deine Adresse(n), komma-getrennt: die **verifizierte primäre** Adresse deines Clerk-Kontos (Groß-/Kleinschreibung, bei Gmail Punkte und `+…` egal). Nur auf Railway eintragen — nie ins Repo, in GitHub oder eine `NEXT_PUBLIC_*`-Variable; das Log nennt nur die Anzahl. Der Owner hat keine Minuten- und Kostengrenze und darf ins Dashboard (`/app/admin`); die technischen Grenzen (Dateigröße, Videolänge) gelten auch für ihn |
| `CLEO_BETA_MINUTES` | `300` | Minuten pro Freigabe-Monat. Die App zeigt, was hier steht; die Nutzungsbedingungen (§ 8) nennen die Zahl selbst: wer sie oder `CLEO_BETA_MONTHS` ändert, ändert auch `BETA_GRANT` in `web/src/lib/legal.ts` |
| `CLEO_BETA_MONTHS` | `12` | Laufzeit einer Freigabe. Sie beginnt mit der **ersten Anmeldung** mit der freigegebenen Adresse, nicht mit dem Hinzufügen: Monat k läuft vom Anmeldetag + k Monate bis zum Anmeldetag + k + 1 Monate (z. B. 3. Dez → 3. Jan → 3. Feb …; nach einer Anmeldung am 31. wechselt der Monat in kürzeren Monaten am Monatsletzten). Bis dahin steht die Adresse als „noch nicht angemeldet“ im Dashboard und zählt nichts. Entfernen stoppt neue Uploads und Exporte sofort; was läuft, läuft zu Ende |
| `CLEO_IDENTITY_TTL_S` | `21600` | wie lange eine bei Clerk nachgeschlagene Adresse gilt (6 h); danach fragt `GET /me` neu. Wer keinen Zugang hat, wird schon nach 30 Sekunden neu nachgeschlagen |
| `CLEO_ANON_CLAIM_UNTIL` | leer | Datum (`2027-01-15`, ISO) oder Unix-Sekunden: danach kann niemand mehr Projekte der offenen Beta (ohne Besitzer) übernehmen. Leer = wie heute. Empfehlung: Tag der Umstellung + 14 Tage |
| `CLEO_COST_GUARD` | `off` | `off`: der alte Tagesdeckel (`CLEO_SPEND_CAP_USD_PER_DAY`) für alle, wie heute. `shadow`: weiter der alte Deckel; was die Kostenbremse ablehnen würde, zählt das Dashboard. `on`: für angemeldete Konten ein Budget aus ihren Minuten (Beta: 22,50 USD in 24 h, 45 USD in 30 Tagen; dann 429 `usage_limit` mit Uhrzeit, wann es weitergeht) und die Notbremse (503 `beta_full_today`); Anonyme (Accounts aus) behalten den alten Deckel. Alle Konten einer freigegebenen Adresse (Gmail-Varianten mit Punkten oder `+…`, ein neu angelegtes Konto) teilen sich die Minuten und **ein** Budget, nicht je eins. Mit einem neuen Freigabe-Monat beginnt auch ein neues Budget: die 24 h zählen nur ab seinem Beginn, die 30 Tage höchstens ab dem Vormonat; damit daraus kein doppeltes Budget wird, gelten über den Wechsel hinweg Obergrenzen: höchstens 31,50 USD in beliebigen 24 h und 51,75 USD in 30 Tagen. Andere Werte = `off` |
| `CLEO_BREAKER_USD_PER_DAY` | `100` | die Notbremse (nur mit Guard `on`): ab so viel Provider-Kosten (Groq, Claude, Modal samt der Daten, die es nach R2 schickt) in 24 h keine neuen Uploads, ab dem Doppelten auch keine Exporte. Deine eigenen Kosten und Kosten-Tests zählen nicht, dich hält sie nie auf, Laufendes läuft weiter. `0` = aus |
| `CLEO_GUARD_USD_PER_MIN` / `CLEO_GUARD_DAY_FACTOR` / `CLEO_GUARD_MONTH_FACTOR` / `CLEO_GUARD_DAY_CEILING` / `CLEO_GUARD_MONTH_CEILING` | `0.10` / `0.75` / `1.5` / `1.4` / `1.15` | die Budgets: 24 h = Tagesfaktor × Minuten × Satz, 30 Tage = Monatsfaktor × Minuten × Satz (Minuten = Abo + Beta-Freigabe). Die Obergrenzen gelten auch über den Wechsel eines Freigabe-Monats hinweg: in beliebigen 24 h höchstens `CLEO_GUARD_DAY_CEILING` × 24-h-Budget, in beliebigen 30 Tagen `CLEO_GUARD_MONTH_CEILING` × 30-Tage-Budget (Beta: 31,50 / 51,75 USD); `0` (oder weniger) schaltet eine aus, Werte zwischen 0 und 1 zählen als 1 |
| `CLEO_SPEND_ALERT_USD_PER_DAY` | `10` | `/status spend_high`; mit Guard `on` auf `50` |
| GitHub-Secret `COST_ALERT_USD_PER_DAY` | leer | nur für eine eigene Schwelle von Ops watch; ohne das Secret gilt dort `CLEO_SPEND_ALERT_USD_PER_DAY` |

Dazu die bestehenden Clerk-Variablen (7.2), jetzt mit Pflichten:
`CLERK_SECRET_KEY` muss auf Railway stehen, sonst kann das Backend
keine bestätigte Adresse lesen — dann erkennt es weder dich noch eine
Beta-Adresse (`/status` → `access_config`, Detail
`identity_unavailable`). `CLERK_AUTHORIZED_PARTIES` kann leer bleiben:
in Produktion gelten dann nur `https://cleocuts.com` und
`https://www.cleocuts.com`. `CLEO_AUTH_TEST` nie auf Produktion (das
Backend startet damit dort gar nicht).

Neue Antworten an die Web-App: 403 `no_access`, 429 `usage_limit`
(`scope`, `resets_at`, `Retry-After`), 402 `quota_exceeded` mit
`resets_at`, 409 `export_limit` (`limit`); `beta_full_today` (503, mit
`resets_at`) heißt mit Guard `on` „Notbremse“.
`GET /me` trägt zusätzlich `access`, `admin` und — auch ohne Billing —
`minutes`.

### 7.6 Clerk einrichten — Checkliste für den Owner

Einmal im Clerk-Dashboard, bevor in 7.7 irgendein Schalter umgelegt
wird (Menünamen können sich bei Clerk ändern; gemeint ist jeweils die
genannte Einstellung):

- [ ] Eine **Production-Instanz** für `cleocuts.com` (nicht die
      Development-Instanz).
- [ ] Domain eintragen und die angezeigten DNS-Records in Cloudflare
      anlegen, alle **DNS only** (graue Wolke): `clerk` und `accounts`
      (CNAME), die Mail-Records `clkmail`, `clk._domainkey`,
      `clk2._domainkey`. Warten, bis Clerk alle als verifiziert zeigt
      (samt Zertifikat).
- [ ] **E-Mail-Adresse:** Pflicht bei der Registrierung, **„Verify at
      sign-up“ an** (Code oder Link). Ohne bestätigte Adresse erkennt
      das Backend niemanden: es vergleicht nur bestätigte primäre
      Adressen.
- [ ] Anmeldewege nach Wahl: E-Mail mit Code, optional Google
      (Google-Adressen kommen bestätigt an).
- [ ] **„Password“ aus** (User & authentication): Die Anmeldung fragt
      nie danach.
- [ ] **„Allow users to delete their accounts“ aus** (User &
      authentication → User model). Bei Clerk ginge nur die Anmeldung
      weg: Ein Tarif liefe weiter und würde abgebucht, Projekte und
      Videos blieben liegen. Konten löscht der Knopf in den
      Einstellungen der App. Die App blendet beides in Clerks Profil
      schon aus; die zwei Schalter sind das zweite Schloss, falls Clerk
      sein Profil einmal umbaut.
- [ ] **Bot-Schutz** bei der Registrierung an (Attack protection → bot
      sign-up protection).
- [ ] Registrierung **offen lassen**: keine Allowlist und kein
      „Restricted“-Modus in Clerk. Wer freigeschaltet ist, hat oft noch
      kein Konto; über den Zugang entscheidet die Beta-Liste in
      CleoCuts (Einstellungen → Admin), nicht Clerk.
- [ ] Das Session-Token **nicht** um eine E-Mail erweitern: das Backend
      liest Adressen nur über die Clerk-API (Secret Key), nie aus dem
      Token.
- [ ] Unter API Keys ablesen und eintragen:
      Publishable key (`pk_live_…`) → Vercel
      `NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY`;
      Secret key (`sk_live_…`) → Vercel `CLERK_SECRET_KEY` **und**
      Railway `CLERK_SECRET_KEY`;
      „Frontend API URL“ → Railway `CLERK_ISSUER`;
      „JWT public key“ (PEM) → Railway `CLERK_JWT_KEY`.
      Keys nur dort eintragen — nie in Chat, Mail, Ticket oder Code.

Dein Konto und ein Testkonto legst du erst an, wenn die Website die
Anmeldung hat (7.7 Schritt 5): auf cleocuts.com „Anmelden“, Adresse,
Code. Ein Konto entsteht dabei von selbst, eine eigene Registrierung
braucht es nicht.

### 7.7 Reihenfolge beim Einschalten (Phase 2)

Löst 7.1 ab, sobald Phase 2 deployt ist. Modal, Railway und Vercel
deployen wie immer von `main`; die Reihenfolge machen die Schalter,
nicht der Deploy-Zeitpunkt.

**A. Dunkel ausliefern (alles aus)**

1. Mergen; Modal, Railway und Vercel deployen (Vercel noch ohne
   Clerk-Keys). Railway legt beim Start die neuen Tabellen und Spalten
   an (Postgres: Schema v6), das Kosten-Ledger (`spend`) füllt sich ab
   jetzt.
2. Prüfen: `GET /me` = `{"auth_enabled": false}`, `/status` = `ALL_OK`,
   Ops inspect zeigt Schema v6. Das Ledger mindestens einen Tag laufen
   lassen.

**B. Accounts an, Gate und Bremse im Schattenbetrieb**

3. Checkliste 7.6 erledigt. Die Nutzungsbedingungen und die
   Datenschutzerklärung der geschlossenen Beta gelesen (du, am besten
   auch ein Anwalt): sie gehen mit Schritt 5 von selbst online.
4. Railway (noch ohne sichtbare Wirkung): `CLERK_SECRET_KEY`,
   `CLERK_JWT_KEY` (empfohlen, geht auch später),
   `CLEO_OWNER_EMAILS=<deine Adresse>`,
   `CLEO_ANON_CLAIM_UNTIL=<Umstellungstag + 14 Tage>`.
5. Vercel: `NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY` + `CLERK_SECRET_KEY` →
   Redeploy (`NEXT_PUBLIC_BILLING_ENABLED` bleibt leer). `/app` geht ab
   jetzt nur mit Login; die API ignoriert die Tokens noch. Die ganze
   Website spricht ab jetzt von der geschlossenen Beta: Startseite (der
   Hauptknopf heißt „Anmelden“), Anmeldung, Einstellungen, Preisseite,
   Nutzungsbedingungen und Datenschutz.
6. Railway in **einer** Änderung: `CLERK_ISSUER`,
   `CLEO_ACCESS_GATE=shadow`, `CLEO_COST_GUARD=shadow`. Zu einer ruhigen
   Zeit (Ops inspect → keine Uploads in flight): ein Upload, der gerade
   läuft, gehört danach keinem Konto (POST /jobs 403); der Nutzer wählt
   das Video neu.
7. Selbst anmelden. Prüfen: `GET /me` zeigt `"access": {"owner": true,
   …}` und `"admin": true` (in der Web-App stehen die Einstellungen dann
   mit „Admin“ ganz oben); im Dashboard (`/app/admin`) steht über den
   Warnungen „Anmeldung: Clerk · Zugang nur für Freigeschaltete:
   Probelauf · Kostenbremse: Probelauf“ und **keine** Warnung „Die
   Einstellungen für den Zugang passen nicht“ (`access_config`). Dann
   die Beta-Adressen hinzufügen (Dashboard → Beta-Liste, mehrere auf
   einmal mit Komma). Früh hinzufügen kostet nichts: die 12 Monate einer
   Adresse beginnen erst mit deren erster Anmeldung. CleoCuts schreibt
   niemandem — sag den Leuten selbst Bescheid. Notweg ohne Dashboard:
   ```bash
   curl -s -X POST https://api.cleocuts.com/admin/beta \
     -H "X-Admin-Token: $CLEO_ADMIN_TOKEN" -H "Content-Type: application/json" \
     -d '{"emails": ["person@example.com"]}'
   ```
   (Adressen nur im JSON-Body, nie in der URL: Railway loggt URLs.)
8. Ein paar Tage beobachten: die Warnung „Im Probelauf …-mal abgelehnt“
   (`shadow_refusals`; erwartet: „kein Zugang“, also Anmeldungen ohne
   Freigabe) und Konten nahe ihrem Kostenlimit (`user_near_limit`, bei den
   Nutzern am gelben Zeichen).

**C. Durchsetzen**

9. Railway `CLEO_ACCESS_GATE=on` → kein Video ohne Freigabe. Rauchtest
   mit dem Testkonto: „Neues Video“ zeigt statt der Upload-Karte „Dieses
   Konto ist nicht in der Beta“, ein Upload per API bekommt 403
   `no_access`. Im Dashboard steht das Konto bei den Nutzern mit „Kein
   Zugang“: dort „Freischalten“ tippen, im Testkonto neu laden → die
   Karte ist da („Noch 300 von 300 Beta-Minuten“), und nach einem Upload
   stehen auf beiden Seiten weniger Minuten. Ein Video dreimal
   exportieren: danach lässt es sich weder nochmal öffnen noch exportieren
   (409 `export_limit`), der letzte Export bleibt herunterladbar.
10. Nach 2–7 Tagen Schattenbetrieb der Bremse ohne Treffer bei
    ehrlichen Nutzern: `CLEO_COST_GUARD=on`,
    `CLEO_SPEND_ALERT_USD_PER_DAY=50`.

**Nie:** `CLERK_ISSUER` setzen, bevor das Frontend Clerk hat (Nutzer
bekämen 401 ohne Login-Seite); und solange es Nutzer gibt, das Gate auf
`on`, bevor Schritt 7 dich als Owner zeigt (gilt nicht für den kurzen
Weg).

#### Der kurze Weg, solange es noch keine Nutzer gibt

Der Schattenbetrieb schützt Leute, die schon dabei sind; ohne sie geht
es in einem Zug. Diese Liste ist vollständig, die Schritte 3 bis 10 oben
brauchst du dann nicht.

1. Checkliste 7.6 erledigt; Nutzungsbedingungen und Datenschutzerklärung
   der geschlossenen Beta gelesen (sie gehen mit Schritt 2 online).
2. Vercel: `NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY` und `CLERK_SECRET_KEY`
   eintragen, neu deployen und warten, bis dort „Ready“ steht. Auf
   cleocuts.com heißt der Hauptknopf jetzt „Anmelden“.
3. Railway, alles in **einer** Änderung: `CLERK_SECRET_KEY` (derselbe
   `sk_live_…`), `CLEO_OWNER_EMAILS` (deine Adresse), `CLERK_ISSUER`,
   `CLEO_ACCESS_GATE=on`, `CLEO_COST_GUARD=on`,
   `CLEO_SPEND_ALERT_USD_PER_DAY=50`. Deployen und warten, bis es läuft.
4. Auf cleocuts.com „Anmelden“: deine Adresse, dann der Code aus der
   Mail. Das Konto entsteht dabei von selbst.
5. Einstellungen: ganz oben steht „Admin“. Tipp darauf. Bei den Warnungen
   steht **keine** „Die Einstellungen für den Zugang passen nicht“. (Eine
   Zeile „Anmeldung: Clerk · Zugang …“ gibt es nur, solange nicht beide
   Schalter an sind: Hier fehlt sie zu Recht.)
6. Test mit einer zweiten eigenen Adresse, in einem privaten Tab:
   anmelden, „Neues Video“ zeigt „Dieses Konto ist nicht in der Beta“. Im
   Admin bei den Nutzern dieses Konto „Freischalten“, im privaten Tab neu
   laden: die Upload-Karte ist da („Noch 300 von 300 Beta-Minuten“). Ein
   kurzes Video hochladen, danach sind es weniger Minuten.
7. Die Beta-Adressen eintragen und den Leuten selbst schreiben: auf
   cleocuts.com „Anmelden“, mit genau dieser Adresse.

**Fehlt „Admin“ in den Einstellungen,** zeigt dir
`cleocuts.com/app/admin`, woran es liegt:

- „Seite nicht gefunden“: Die Adresse in `CLEO_OWNER_EMAILS` ist nicht
  die, mit der du angemeldet bist (sie steht in den Einstellungen).
- „Wer du bist, lässt sich gerade nicht prüfen“: `CLERK_SECRET_KEY` auf
  Railway fehlt oder ist falsch, oder Clerk antwortet nicht. Im
  Railway-Log steht dann `[identity] Clerk user lookup failed: HTTP 401`
  (falscher Schlüssel) oder ein anderer Grund.

Auf Railway berichtigen, neu laden (höchstens eine Minute warten);
verloren geht dabei nichts.

### 7.8 Rollback (Phase 2)

- **Pro Schalter**, jederzeit, in jeder Reihenfolge, die Nutzer bedient
  lässt: `CLEO_COST_GUARD=off` → sofort wieder der alte Tagesdeckel
  (die Kostenbuchungen dafür laufen weiter mit). `CLEO_ACCESS_GATE=shadow`
  oder `off` → niemand wird mehr wegen fehlender Freigabe abgewiesen;
  Login bleibt Pflicht, solange `CLERK_ISSUER` gesetzt ist.
- **Accounts ganz aus** (7.1b, erweitert): **zuerst** Gate `off` und
  Guard `off`, **dann** `CLERK_ISSUER` entfernen, dann die Clerk-Keys
  auf Vercel + Redeploy. Gate `on` ohne `CLERK_ISSUER` sperrt jede
  Verarbeitung für alle (401, gewollt: ohne Login darf es nie wieder
  gratis Videos geben) — darum diese Reihenfolge.
- **Code:** den vorigen Commit deployen. Schema v6 bleibt (nur
  hinzugefügt; älterer Code warnt nur „schema newer“); Beta-Liste,
  Minuten und Kosten-Ledger bleiben für ein neues Deploy erhalten. Kein
  Zurück-Migrieren. **Achtung:** der Code vor Phase 2 kennt
  `CLEO_ACCESS_GATE`, `CLEO_COST_GUARD`, `CLEO_OWNER_EMAILS` und
  `CLEO_ANON_CLAIM_UNTIL` nicht. Ist `CLERK_ISSUER` gesetzt (Phase B
  oder C), kann damit **jedes** Clerk-Konto wieder Videos hochladen und
  exportieren — die Registrierung ist offen (7.6) —, und an Kosten hält
  nur der alte Tagesdeckel `CLEO_SPEND_CAP_USD_PER_DAY` (25 USD, für
  alle, auch für dich); die Beta-Liste gilt dann nicht. Vor einem
  Code-Rollback darum entweder das bewusst in Kauf nehmen, den Deckel
  senken, oder für die Dauer die Registrierung in Clerk einschränken
  (Restrictions: Allowlist oder „Restricted“ — das hält neue Konten
  auf, nicht die schon angelegten).
- **Daten:** Beta-Liste, Minuten und Kosten-Ledger sind in den Backups,
  die der Phase-2-Code macht (8.4); ein Restore eines solchen Backups
  behält Freigaben und Minuten. Die nächtlichen Backups des älteren
  Codes nach einem Code-Rollback enthalten sie **nicht** — er kennt
  weder die Beta-Liste noch den Kosten-Ledger noch den Beta-Anteil der
  Minuten. Darum **vor** dem Code-Rollback ein Backup machen und
  behalten (`python -m backend.pg_backup run`, dann `download`, 8.4 —
  die nächtlichen Dumps werden nach 14 Tagen gelöscht) und für einen
  Restore ein Backup aus der Phase-2-Zeit nehmen. Wird doch ein Backup
  des älteren Codes eingespielt, legt der Phase-2-Code beim nächsten
  Start die fehlenden Tabellen und Spalten leer an (Log: `[db] WARNING:
  schema v6 is recorded, but its tables or columns are missing …`): die
  Beta-Liste ist dann leer (Adressen neu eintragen; jede Freigabe
  beginnt mit der nächsten Anmeldung neu), der Kosten-Ledger fängt von
  vorn an.

### 7.9 Verkaufen: Bestellung, Vertragsmails, Kündigen, Widerrufen

Alles hier hängt am Schalter aus 7.2: Solange die Stripe-Variablen fehlen,
antwortet keine der neuen Adressen, es geht keine Mail raus und es wird
nichts gespeichert. Der Kunde bestellt auf unserer Seite („Zahlungspflichtig
bestellen“), bei Stripe bezahlt er nur noch. Sein Tarif startet erst, wenn
der Maildienst die Vertragsmail angenommen hat (oder der Kunde den ganzen
Vertrag als PDF gespeichert hat). Klappt beides 7 Tage lang nicht, geht das
Geld von selbst zurück. Wer nicht bezahlt, dessen Bestellung endet nach 24
Stunden.

| Variable (Railway) | Was | Ohne sie |
|---|---|---|
| `RESEND_API_KEY` | Schlüssel des Maildiensts Resend, Recht „Full access“ | kein Verkauf (Grund `mail`) |
| `CLEO_MAIL_FROM` | Absender, zum Beispiel `CleoCuts <hallo@example.com>`, von einer Domain, die bei Resend bestätigt ist | kein Verkauf (Grund `mail`) |
| `CLEO_OPERATOR_NAME`, `CLEO_OPERATOR_STREET`, `CLEO_OPERATOR_CITY`, `CLEO_OPERATOR_PHONE`, `CLEO_OPERATOR_EMAIL` | dein Name, Straße und Hausnummer, PLZ und Ort, Telefon, Support-Adresse. Sie stehen auf der Bestellseite, in den AGB, in der Widerrufsbelehrung und in jeder Mail. **Genau gleich ins Impressum** (`web/src/lib/legal.ts`) | Platzhalter in [Klammern]; mit einem Live-Schlüssel kein Verkauf (Grund `operator`) |
| `CLEO_OPERATOR_HOURS` | wann jemand ans Telefon geht | „Mo bis Fr 10 bis 12 Uhr“ |
| `CLEO_SALE_PAUSED` | `1` = keine neuen Bestellungen und Wechsel, egal was der Schalter im Dashboard sagt. Kündigen, Widerrufen, Mails und Erstattungen laufen weiter | der Schalter im Dashboard gilt |
| `CLEO_REORDER_PAUSE_DAYS` | Tage, die jemand nach einem Widerruf bis zur nächsten Bestellung wartet. Am Tag, den die Seite nennt, geht es wieder. Die Pause gilt für die Person: auch mit einem anderen Konto derselben E-Mail-Adresse (bei Gmail egal, mit welchen Punkten oder welchem `+…`) und auch, wenn das Konto von damals gelöscht ist. Steht der Widerruf noch auf deiner Vertragsliste, zählt sie ab dem Tag, an dem er kam; gibst du nichts zurück, gibt es keine | `0` = keine Pause |
| `CLEO_CHECKOUT_TERMS_BOX` | `0` = das Häkchen über Stripes Knopf weglassen. Mit Häkchen braucht Stripe den AGB-Link in den öffentlichen Angaben | Häkchen an |
| `CLEO_CONTRACT_NOTICE_TO` | wohin die Nachricht geht, wenn auf der Vertragsliste etwas Neues steht | erste Adresse aus `CLEO_OWNER_EMAILS` |
| `CLEO_GUARD_DAY_FACTOR_PAID` | Kostenbremse je Tag für Konten mit Tarif (US-Dollar je Tarifminute sind 0,10 mal dieser Wert) | `1.1` |
| `CLEO_GUARD_MONTH_FACTOR_PAID` | dasselbe für 30 Tage. Reicht für zwei ganze Tarifmonate, die in 30 Tage fallen | `2.2` |

Mit der ersten Verlängerung zählt die Bremse je Tag ab dem neuen bezahlten
Monat, wie bei einer Beta-Freigabe: Alle Minuten am letzten Tag des einen und
am ersten des nächsten Monats gehen. Darüber liegt für bezahlte Minuten eine
Obergrenze von 2,1 Tages- und 1,6 Monatsbudgets (fest im Code; höhere Werte
aus 7.5 gelten).

**Reihenfolge**

1. **Resend** (resend.com): Konto anlegen, Domain hinzufügen, die
   angezeigten DNS-Einträge in Cloudflare setzen (**DNS only**), warten bis
   „Verified“. Dann einen Schlüssel mit „Full access“ anlegen. Damit fragt
   das Backend nach jeder Vertragsmail, ob sie angekommen ist. Mit „Sending
   access“ geht der Verkauf auch, aber von einer Vertragsmail, die
   zurückkommt, erfährst du nichts; das steht dann auf der Karte „Verkauf“.
2. **Stripe** wie in 7.2 „Einmal in Stripe einrichten“, erst in der
   Sandbox: Managed Payments an, AGB-Link und Support-E-Mail eintragen,
   Schlüssel kopieren. Produkte, Preise, Webhook und Portal legt das
   Backend an.
3. **Railway, Grundeinstellungen:** `CLEO_UPLOAD_MODE=multipart`. Die
   Speicherregel (Abschnitt 14) ist an. Mit `CLEO_STORAGE_RULE=report`
   startet der Verkauf nicht: Die Bestellseite verspricht 30 und 90 Tage,
   und danach würde nichts gelöscht. Die Längen (60 und 30 Minuten) gelten von selbst,
   solange `CLEO_MAX_MINUTES` und `CLEO_MAX_MINUTES_LIGHT` nichts
   Kleineres sagen.
   `CLEO_OWNER_EMAILS` steht seit der Beta; ohne sie oder
   `CLEO_CONTRACT_NOTICE_TO` erfährst du von neuen Fällen nichts.
   `CLEO_BREAKER_USD_PER_DAY` anheben, bevor viele kommen: Zwei
   Studio-Kunden mit dem teuersten Material an einem Tag (je 69,30 USD)
   würden sonst die Uploads aller anhalten. Welche Grenze wann kommt:
   OPERATIONS.md „Wenn viele Kunden kommen“.
4. **Railway, dein Name:** `CLEO_OPERATOR_…`, `RESEND_API_KEY`,
   `CLEO_MAIL_FROM`.
5. **Railway, der Sandbox-Schlüssel** als `STRIPE_SECRET_KEY` → binnen
   einer Minute ist Billing an, nur für dich (und `CLEO_BILLING_TESTERS`).
   Log: `[billing] Stripe is set up: 3 plans, the webhook, a payment page`
   und beim nächsten Start `[billing] TEST MODE`. Fehlt noch etwas, steht
   es im Dashboard und als `Stripe isn't set up yet: …` im Log; das Backend
   versucht es alle fünf Minuten wieder. Dann durchspielen: bestellen,
   zahlen, Mail mit zwei PDFs ansehen (Gmail und iCloud), Tarif rauf mit und
   ohne Bankfreigabe, runter, widerrufen, kündigen, erstatten. Und einmal
   einen Wechsel nach oben ohne Bankfreigabe stehen lassen und das Abo in
   Stripe sofort beenden: Ein paar Minuten später darf dort keine Rechnung
   der Person mehr offen sein. Sonst erlaubt Managed Payments das Stornieren
   nicht (die Doku sagt es nicht), und solche Rechnungen kommen als Fall
   „Eine alte Rechnung lässt sich noch bezahlen“ ins Dashboard.
   Alle anderen merken davon nichts: Sie sehen weder Preise noch Tarife,
   ihr `GET /me` sagt weiter `billing.enabled: false` (`reason`
   `testers_only`). Nur wer die Schnittstelle selbst aufruft, findet in
   `GET /billing/config` schon Preise und Betreiberangaben. Auch AGB und Widerrufsbelehrung (`/billing/terms`,
   `/billing/documents/…`) sieht nur ein angemeldeter Tester, alle anderen
   bekommen 404.
6. **Live:** den Live-Schlüssel an die Stelle des Sandbox-Schlüssels. Es
   bleibt dabei, dass nur du und die Tester etwas davon sehen, und du
   kannst einmal mit echtem Geld kaufen und widerrufen.
7. **Verkauf starten:** im Dashboard, für alle (`POST /admin/sale {"open":
   true}`). Geht erst, wenn nichts mehr fehlt. Ab jetzt sind Preise und AGB
   öffentlich. Am selben Knopf pausierst du ihn und machst weiter.
   `GET /billing/config` muss danach `"testers_only": false` und `"sale":
   {"open": true}` sagen, sonst steht der Grund daneben:

| `reason` | Was fehlt |
|---|---|
| `paused` | im Dashboard pausiert, oder `CLEO_SALE_PAUSED` ist an |
| `stripe` | Stripe macht noch keine Bezahlseite. Im Dashboard steht, warum: Das Backend ist noch dabei (`stripe_setting_up`), Schlüssel falsch oder ohne Rechte (`stripe_key`, `stripe_rights`), Schlüssel eines anderen Kontos als dem mit unseren Verträgen (`stripe_other`), Managed Payments nicht an (`stripe_managed`), AGB-Link fehlt (`stripe_terms`), Konto nicht freigeschaltet (`stripe_account`), sonst der Schritt, der nicht ging |
| `operator` | Name, Anschrift, Telefon oder E-Mail fehlt (nur mit Live-Schlüssel) |
| `mail` | `RESEND_API_KEY` oder `CLEO_MAIL_FROM` fehlt oder ist falsch geschrieben |
| `rules` | eine Einstellung hält nicht, was die Bestellseite verspricht (3 Exporte, 30 und 90 Tage und danach wirklich gelöscht, 60 und 30 Minuten, 10 GB, mindestens 1 Minute je Video): Schritt 3 |
| `terms` | in den AGB steht ein Platzhalter in [Klammern]: `DATA_PAGE`, `DATA_FORMAT` oder `INTERNAL_DATA` in `backend/terms_text.py` (nur mit Live-Schlüssel) |
| `price_tax`, `price_currency`, `price_interval` | der Preis ist nicht „inklusive Steuer“, nicht Euro, nicht monatlich: neuen Preis anlegen |
| `price_missing`, `price_unknown` | keine Preis-ID eingetragen; Stripe kennt sie nicht oder antwortet gerade nicht |

- **Nie Billing ausschalten, sobald jemand einen Vertrag hat:** Dann wären
  auch Kündigen und Widerrufen weg, und beides muss immer gehen. Zum Anhalten
  des Verkaufs ist der Schalter im Dashboard da (oder `CLEO_SALE_PAUSED=1`).
  Aus demselben Grund nie von Live auf Sandbox-Schlüssel zurück: Dann sieht
  das Backend die echten Verträge nicht. Es richtet mit so einem Schlüssel
  nichts ein (`stripe_other`), und was Kunden in der Zeit erklären, steht als
  Fall auf deiner Liste.
- **Betreiberangaben ändern** (Umzug, neue Nummer): die Variablen **und**
  `web/src/lib/legal.ts` am selben Tag. Alte Verträge behalten ihren Text.
  Passt beides nicht zusammen, steht es für dich (angemeldet) oben auf dem
  Impressum, der Datenschutzerklärung und den AGB.
- **Server umziehen** (andere Region bei Railway oder Cloudflare, ein anderer
  Anbieter als Modal): am selben Tag die Seite „Wo deine Daten liegen“
  ändern (`web/src/app/data/DataText.tsx`). Wo sie stehen, zeigt der Workflow
  „Ops inspect“ (Actions) unter „places“.

---

## 8. Postgres (`DATABASE_URL`)

Sobald `DATABASE_URL` gesetzt ist, ist **Postgres die Quelle der
Wahrheit** für Jobs, User, Abos, Minuten-Ledger (`usage`),
Webhook-Events und `meta` (Media-/Checkout-Secret). Ohne bleibt alles
wie bisher auf SQLite (`/data/cleo_jobs.db`) — das bleibt für lokale
Entwicklung, Tests und als Fallback. Code: `backend/db.py` (Auswahl +
Umstieg), `backend/pg.py` (Pool, Schema, Stores), `backend/pg_cutover.py`
(Kopie SQLite → Postgres), `backend/pg_backup.py` (Backups).

### 8.1 Variablen (Railway → Backend-Service)

```
DATABASE_URL           = ${{Postgres.DATABASE_URL}}
                         (Railway-Referenz auf den Postgres-Service, privates
                          Netz, direkte Verbindung — so lassen. Neon & Co.:
                          die DIREKTE URL nehmen, nicht die "pooled"; siehe
                          unten)
CLEO_DB_BACKEND        = leer lassen (= Postgres, wenn DATABASE_URL gesetzt).
                         sqlite   → SQLite erzwingen (Rollback, siehe 8.3)
                         postgres → Postgres Pflicht: ohne DATABASE_URL
                                    startet das Backend nicht
CLEO_DB_POOL_MAX       = optional, Default 30 Verbindungen pro Prozess (sie
                         öffnen sich erst bei Bedarf; Postgres erlaubt 100,
                         und bei einem Deploy laufen kurz zwei Server)
CLEO_DB_BOOT_WAIT_S    = optional, Default 180: so lange wartet ein Boot
                         nach dem Umzug auf ein nicht erreichbares Postgres
                         (Retry mit Backoff), bevor er abbricht (8.2)
CLEO_PG_BACKUP_KEEP_DAYS = optional, Default 14 (Backups in R2, 8.4)
CLEO_SQLITE_COPY_KEEP_DAYS = optional, Default 14: so lange bleibt die
                         SQLite-Datei nach dem Umzug liegen, dann löscht
                         das Backend sie (8.2); "off" = behalten
```

Verbindung: Pool (1–`CLEO_DB_POOL_MAX`), 5 s Connect-Timeout,
`statement_timeout` 15 s, jede Schreiboperation in einer eigenen
Transaktion. `GET /ready` prüft die DB über den Pool.

**Kurzer Postgres-Ausfall** (Restart/Redeploy des Postgres-Service):
Requests scheitern, solange Postgres weg ist (`/ready` → 503). Der Pool
baut danach binnen Sekunden neu auf (Reconnect-Zyklen à 20 s statt
wachsender Pausen bis 2 min). Analyse-/Render-Worker wiederholen ihre
Status-Schreibvorgänge bis zu 3 min; hält der Ausfall länger, wird eine
fertige Analyse als unser Fehler gewertet (Fehler + Minuten zurück), ein
Render geht zurück in den Review. Ein Job, dessen Worker dabei ganz
ausgestiegen ist, wird vom stündlichen Retention-Loop nach 10 min ohne
Änderung aufgeräumt wie bei einem Neustart (`[jobs] settled … running
job(s) whose worker is gone`) — nicht erst beim nächsten Deploy.

**Pooled URL / PgBouncer (Transaction-Pooling):** `statement_timeout`
15 s und die Zeitzone UTC setzt das Backend per `SET` einmal pro
Verbindung (Session-Ebene). Hinter einem Transaction-Pooler landet jede
Transaktion auf irgendeiner Server-Verbindung — die Einstellungen gelten
dort **nicht** (der 15-s-Timeout fehlt still), und sie können auf fremde
Verbindungen durchschlagen. Deshalb die direkte URL nehmen. Geht es nur
über den Pooler, die Werte auf der Rolle setzen (einmal, in der
Postgres-Konsole; `<user>` = der User aus der URL):

```sql
ALTER ROLE <user> SET statement_timeout = '15s';
ALTER ROLE <user> SET timezone = 'UTC';
```

**Weiterhin `--workers 1`** (Dockerfile) und **ein** Replica: die DB ist
jetzt mehrprozess-sicher (Row-Locks, Compare-and-set, Advisory-Locks für
das Minutenkonto, UNIQUE auf dem Upload-Key), aber Warteschlange,
Admission-Control und die Reihenfolge der Editor-Speicherungen sind noch
Prozess-Speicher, und der Boot-Check würde die laufenden Jobs eines
zweiten Workers als "interrupted" markieren. Das ändert erst die
DB-Task-Queue (WP4).

### 8.2 Automatischer Umzug (erster Boot mit `DATABASE_URL`)

Nichts manuell kopieren. Ablauf:

1. Railway: **+ New → Database → PostgreSQL** im selben Projekt.
2. Backend-Service → Variables: `DATABASE_URL = ${{Postgres.DATABASE_URL}}`
   → Deploy. **Das Volume `/data` bleibt gemountet** — daraus wird kopiert.
3. Beim Start (vor allem anderen): Schema anlegen, dann — nur wenn in
   Postgres `meta.migrated_from_sqlite` fehlt — unter einem globalen Lock
   **alle Tabellen in EINER Transaktion kopieren**, prüfen (Zeilen pro
   Tabelle; pro User die Summe der nicht erstatteten `seconds_billed`),
   Marker setzen, committen. Dauert Sekunden bis ~1 min (5k Jobs ≈
   250 MB); der Healthcheck-Timeout (300 s) reicht.
4. Die SQLite-Datei wird **nicht** umbenannt oder gelöscht (read-only
   Backup). Daneben entsteht `/data/cleo_jobs.db.migrated-to-postgres`.
5. **14 Tage nach dem Umzug** (`CLEO_SQLITE_COPY_KEEP_DAYS`) löscht das
   Backend die SQLite-Datei samt `-wal`/`-shm` (stündliche Prüfung im
   Retention-Loop). Sie enthält den Stand vom Umzug, also auch Projekte,
   die seitdem gelöscht wurden; die Datenschutzerklärung nennt nur die
   Backups in R2 (8.4). Die Marker-Datei bleibt und schützt weiter (siehe
   "Sicherung gegen Split-Brain"). Gelöscht wird nur eine Datei, deren
   Daten ein abgeschlossener Umzug kopiert hat — nie die eines Deployments,
   dessen Postgres leer angefangen hat ("fresh"). Log:
   `[db] removed the SQLite file from before the cutover to Postgres (…)`;
   `ops-inspect` zeigt den Stand ("SQLite file from before the cutover").

**Im Log prüfen** (Deployments → Logs):

```
[db] applied schema migration(s) [1]
[db] migrated SQLite → Postgres (postgres.railway.internal:5432/railway):
     meta=3, users=…, subscriptions=…, usage=…, billing_events=…, jobs=…,
     job_keys=… The SQLite file stays as a read-only backup: /data/cleo_jobs.db
[db] backend: postgres (postgres.railway.internal:5432/railway, pool max 10, schema v1)
```

Bei jedem späteren Boot nur noch die letzte Zeile. Gegenprobe in der
Postgres-Konsole (Railway → Postgres → Data/Query):

```sql
SELECT value FROM meta WHERE key = 'migrated_from_sqlite';  -- Zeit + Zählungen
SELECT count(*) FROM jobs;  SELECT count(*) FROM usage;
```

**Wenn der Umzug scheitert**, läuft das Backend normal weiter — auf
SQLite, für diese Prozess-Laufzeit. In Postgres ist dann nichts
geschrieben (Rollback); der nächste Boot versucht es erneut. Drei Arten:

1. **Eine Zeile ist kaputt** — nur dann nennt die Meldung eine Zeile und
   endet auf `fix or delete it in SQLite`:

   ```
   [db] MIGRATION FAILED — staying on SQLite: jobs row 'abc123def456' can't be read (…) — fix or delete it in SQLite
   ```

   Das gibt es nur bei Datenfehlern: die Zeile ist kein JSON / kein Job
   (`can't be read`), ein Wert passt nicht (`usage row '…': usage.created_at:
   … is not a Unix time`), wir konnten sie nicht schreiben (Python-Fehler
   beim Umwandeln, `DataError`), oder Postgres lehnt sie als Daten ab
   (SQLSTATE-Klasse 22 "data exception", z.B. `InvalidTextRepresentation`,
   oder 23 "integrity constraint", z.B. `UniqueViolation`). Dann diese
   Zeile in SQLite reparieren oder löschen — über die Railway-Shell:
   `python -c "import sqlite3; c = sqlite3.connect('/data/cleo_jobs.db'); c.execute(\"DELETE FROM jobs WHERE id = 'abc123def456'\"); c.commit()"`
   (löscht das Projekt eines echten Users: vorher `SELECT data …` ansehen)
   und neu deployen/restarten.
2. **Postgres oder die Verbindung ist ausgefallen** (Verbindung weg,
   `QueryCanceled`, `AdminShutdown`, `DiskFull`, `PoolTimeout`, …) —
   dann nennt die Meldung **keine** Zeile:

   ```
   [db] MIGRATION FAILED — staying on SQLite: copying jobs to Postgres failed (OperationalError: …) — the database or the connection failed, not a row: nothing was committed and nothing needs fixing in SQLite; the next boot tries again
   ```

   **Nichts in SQLite löschen** — an den Daten liegt es nicht. Postgres
   wieder zum Laufen bringen (bei `DiskFull`: Postgres-Volume
   vergrößern; der Umzug schreibt etwa das Doppelte der SQLite-Größe,
   WAL eingerechnet) und neu starten.
3. **Die SQLite-Datei selbst ist nicht lesbar** (beschädigte Seite auf
   dem Volume) — keine Zeile, und Postgres ist nicht schuld:

   ```
   [db] MIGRATION FAILED — staying on SQLite: reading jobs from SQLite failed (DatabaseError: database disk image is malformed) — the SQLite file can't be read, not Postgres: nothing was committed. A damaged file fails every boot like this until it is checked (PRAGMA integrity_check) and repaired or restored (DEPLOY.md 8.2)
   ```

   Ein Neustart hilft hier **nicht** — jeder Boot scheitert gleich, und
   das Backend läuft solange auf der beschädigten Datei weiter (soweit
   sie lesbar ist). Über die Railway-Shell prüfen:
   `python -c "import sqlite3; print(sqlite3.connect('/data/cleo_jobs.db').execute('PRAGMA integrity_check').fetchall())"`.
   Dann die Datei reparieren — Kopie ziehen, lokal
   `sqlite3 kopie.db .recover | sqlite3 gerettet.db`, Zählungen
   vergleichen (was auf der kaputten Seite stand, fehlt danach), die
   gerettete Datei bei gestopptem Backend nach `/data/cleo_jobs.db`
   legen (alte `cleo_jobs.db-wal` / `-shm` daneben entfernen) — oder ein
   Volume-Backup zurückspielen — und neu deployen.

`Postgres table … already has rows but meta.migrated_from_sqlite is
missing` heißt: `DATABASE_URL` zeigt auf eine benutzte Datenbank — eine
leere nehmen.

Ohne SQLite-Datei (frisches Deployment ohne Volume) wird nur das Schema
angelegt (`[db] fresh Postgres database …`). **Achtung:** fehlt beim
ersten Boot versehentlich das Volume, gilt die Datenbank danach als
"fresh" und es wird später nichts mehr kopiert — dann den Postgres-Inhalt
leeren (neue Datenbank) und mit Volume neu starten.

**Sicherung gegen Split-Brain:** Die `.migrated-to-postgres`-Datei wird
**vor** dem Commit des Umzugs geschrieben (fsync, zuerst als "pending");
scheitert das (z.B. Volume voll), wird nichts committet und der Boot
bleibt auf SQLite. Solange die Datei existiert:

- Ist Postgres beim Boot nicht erreichbar, versucht es der Boot
  `CLEO_DB_BOOT_WAIT_S` lang (Default 180 s, Backoff bis 30 s) weiter und
  bricht dann ab (`[db] NOT STARTING: [db] Postgres (…) failed and this
  deployment was already cut over …`) — statt still auf der veralteten
  SQLite-Kopie zu laufen. Railway startet den Container danach **nur
  gemäß Restart Policy** neu: mit dem Default ("On Failure", max. 10
  Versuche) ist nach ~10 × 3 min Schluss und der Service bleibt aus, bis
  jemand neu deployt. Deshalb Restart Policy `Always` (2.2) — dann läuft
  das Backend von selbst wieder an, sobald Postgres zurück ist.
- Zeigt `DATABASE_URL` auf eine Datenbank **ohne** Umzugs-Marker (neu
  angelegt, geleert, falsche Referenz), startet der Boot **nicht** — egal
  ob die SQLite-Datei noch da ist: die alte SQLite-Kopie wird nicht
  erneut importiert (sie hätte gelöschte Projekte, verbrauchte Minuten
  und alte Abos zurückgebracht), und ohne SQLite-Datei wird die leere
  Datenbank nicht als "fresh" übernommen (alle Projekte, Minuten und
  Abos wären scheinbar weg, alle signierten Media-Links kaputt). Log:
  `[db] NOT STARTING: [db] refusing to start: Postgres (…) has no cutover
  marker but … says this SQLite file was already migrated …`. Abhilfe:
  `DATABASE_URL` auf die richtige Datenbank zeigen lassen oder ein Backup
  einspielen (8.4) — bei einem Restore erst `DATABASE_URL` umstellen,
  wenn der Restore durch ist. Nur wer den alten Stand bewusst importieren
  (bzw. ohne SQLite-Datei bewusst leer anfangen) will, löscht die Datei
  (8.3).

Nicht die `.migrated-to-postgres`-Datei löschen, um einen Boot-Abbruch
zu "reparieren".

Scheitert der Umzug in einem Prozess, prüft er vor dem Rückfall auf
SQLite noch einmal Postgres (wartet dabei auf einen gerade kopierenden
anderen Prozess): hat inzwischen jemand umgezogen, läuft er auf
Postgres. Ist er doch auf SQLite gelandet und zieht später ein anderer
Prozess um, beendet er sich (`[db] !!! another process cut over to
Postgres …`, Exit 1); der Neustart läuft auf Postgres.

### 8.3 Rollback

`CLEO_DB_BACKEND=sqlite` setzen → Deploy: das Backend läuft wieder auf
`/data/cleo_jobs.db` (Log: `[db] !!! WARNING: running on SQLite …`).
**Nur direkt nach dem Umzug sinnvoll:** alles, was seit dem Umzug in
Postgres geschrieben wurde (neue Jobs, Abos, Minuten), ist in SQLite
**nicht** enthalten und wird nicht zurückkopiert. Nach 14 Tagen ist die
SQLite-Datei gelöscht (8.2, Schritt 5) — danach führt der Weg zurück nur
über ein Backup (8.4). Umgekehrt landet, was
während des Rollbacks in SQLite geschrieben wird, beim Zurückschalten
nicht in Postgres (der Marker ist gesetzt). Für einen zweiten, sauberen
Umzug: neue leere Postgres-Datenbank, `.migrated-to-postgres`-Datei
löschen, `CLEO_DB_BACKEND` entfernen, deployen.

### 8.4 Backups + Restore

- **Automatisch:** mit Postgres **und** R2 (`R2_*`-Variablen) lädt das
  Backend einmal pro 24 h (stündliche Prüfung im Retention-Loop, genau
  ein Prozess) einen logischen Dump nach
  `backups/pg/<YYYY-MM-DD>.sql.gz` in den R2-Bucket (alle Tabellen, eine
  konsistente Momentaufnahme) und löscht Dumps älter als 14 Tage. Log:
  `[backup] backups/pg/2026-09-28.sql.gz: 12.3 MB, rows {…}`; Fehler:
  `[backup] Postgres backup FAILED: …` (ERROR, mit `SENTRY_DSN` auch in
  Sentry; nächste Stunde neuer Versuch). Kommt 36 h lang kein Dump nach
  R2, meldet `GET /status` `backup_stale` (OPERATIONS.md).
  Der Dump enthält auch das Media-/Checkout-Secret → Bucket privat halten.
  Empfohlen: `R2_BACKUP_BUCKET` = ein eigener Bucket nur für die Dumps
  (gleicher Account, der Railway-Token braucht Zugriff) — dann kann der
  Modal-Token (nur Media-Bucket, 10.2) die Backups nicht lesen. `list`
  und `download` unten nehmen automatisch diesen Bucket.
- **Zweite Ebene:** Railway → Postgres-Service → **Backups** aktivieren
  (Volume-Snapshots, Zeitplan täglich/wöchentlich).
- **Sofort ein Backup:** Railway-Shell des Backends:
  `python -m backend.pg_backup run` (nach R2) oder
  `python -m backend.pg_backup export /tmp/now.sql.gz` (Datei).

**Restore** (in eine **leere** Datenbank — nie über die laufende):

1. Dump holen: `python -m backend.pg_backup list`, dann
   `python -m backend.pg_backup download backups/pg/2026-09-28.sql.gz /tmp/b.sql.gz`
   (oder im Cloudflare-Dashboard herunterladen).
2. Leere Datenbank anlegen (Railway: neuer Postgres-Service, oder
   `CREATE DATABASE restore_0928;` auf dem bestehenden Server).
3. Einspielen — eins von beiden:
   `gunzip -c /tmp/b.sql.gz | psql "<NEUE_URL>" -v ON_ERROR_STOP=1`
   oder `DATABASE_URL="<NEUE_URL>" python -m backend.pg_backup restore /tmp/b.sql.gz`
   (legt das Schema selbst an; bricht ab, wenn die Ziel-DB nicht leer ist).
4. Backend-`DATABASE_URL` auf die neue Datenbank zeigen lassen, deployen.
   Der Dump enthält den Umzugs-Marker → es wird nichts erneut aus SQLite
   kopiert. Log: `[db] backend: postgres (…)`.


## 9. Fehlerberichte (Sentry), Sicherheits-Header, Modal-Grenzen

### 9.1 Sentry (aus, bis ein DSN gesetzt ist)

- **Backend (Railway):** `SENTRY_DSN` = DSN eines Sentry-*Python*-Projekts.
  Optional `SENTRY_ENVIRONMENT` (sonst `RAILWAY_ENVIRONMENT_NAME`) und
  `SENTRY_TRACES_SAMPLE_RATE` (leer/0 = kein Tracing, bleibt im Gratis-Kontingent).
  Log beim Start ohne DSN: nichts; mit DSN und fehlendem Paket: eine Warnung.
- **Website (Vercel):** `NEXT_PUBLIC_SENTRY_DSN` (eigenes *Browser*-Projekt),
  danach neu deployen (`NEXT_PUBLIC_*` wird beim Build eingebacken).
- **Beide zusammen ein- oder ausschalten:** die Datenschutzseite nennt die
  Fehlerberichte, sobald `NEXT_PUBLIC_SENTRY_DSN` gesetzt ist.
- In Sentry je Projekt: *Settings → Security & Privacy* → "Prevent Storing
  of IP Addresses" und den serverseitigen "Data Scrubber" einschalten.
- Gemeldet werden: unerwartete Fehler in Requests, fehlgeschlagene Analysen
  und Renders (Tag `phase`, `job_id`) und fehlgeschlagene Stripe-Webhooks.
  Tokens, E-Mails, Query-Strings und Request-Bodies werden vorher entfernt
  (`backend/observability.py`).

### 9.2 Sicherheits-Header

Kommen immer, ohne Variable: Backend über `backend/security_headers.py`
(nosniff, no-referrer, DENY, HSTS, `Cross-Origin-Resource-Policy:
cross-origin`), Website über `web/next.config.ts` (CSP, HSTS, …). Wer der
Website eine neue externe Quelle hinzufügt (Skript, Bild, API), muss sie in
der CSP in `web/next.config.ts` erlauben.

### 9.3 Modal-Render: Zeitgrenzen (Defaults passen, nur bei Bedarf setzen)

| Variable | Default | Wirkung |
|---|---|---|
| `CLEO_MODAL_POLL_S` | 10 | so oft wird auf das Ergebnis gewartet/geprüft |
| `CLEO_MODAL_DEADLINE_S_BASE` / `_PER_S` / `_PER_GB` / `_MAX` | 240 / 6 / 60 / 3720 | Render-Frist: 240 s + 6 × Videolänge + 60 s pro GB Mezzanine, höchstens 62 min → `render_timeout`. Modal selbst bricht `render_r2` nach 60 min ab, `render_burn_concat` (der Default-Weg) schon nach **30 min** |
| `CLEO_MODAL_START_TIMEOUT_S` | 120 | Aufruf nach 120 s nicht gestartet → gilt als nicht angenommen (unten; 0 = aus) |
| `CLEO_MODAL_HEARTBEAT_S` | 300 | Lebenszeichen am Job während langer Renders (0 = aus) |
| `CLEO_MODAL_TRANSFER_S_MAX` | 3600 | Obergrenze für Upload/Download zu Modal |
| `CLEO_MODAL_TRANSFER_IDLE_S` | 300 | Download bricht ab, wenn so lange keine Daten kommen |
| `MODAL_MAX_THROTTLE_WAIT` | 60 | wie lange der Modal-Client bei Drosselung wartet |

Nimmt Modal nichts an (Ausgabenlimit, gedrosselt, nicht erreichbar),
**wartet** ein Export mit der Warteschlange (Abschnitt 11) bis zu 30 min
(`CLEO_RENDER_HOLD_S`) und läuft dann von selbst weiter. Dauert es länger,
endet er mit `render_unavailable`: der Job geht zurück in den Editor, der
Nutzer kann später erneut exportieren. Ohne Warteschlange passiert das
sofort. Überwachung und Alarme: `OPERATIONS.md`.

### 9.4 Tagesdeckel, `/status`, API-Doku

| Variable (Railway) | Default | Wirkung |
|---|---|---|
| `CLEO_SPEND_CAP_USD_PER_DAY` | `25` | Ausgaben der letzten 24 h (Buchungen wie `/admin/costs` `spend_last_24h_usd`, ohne Kosten-Tests), ab denen neue Uploads 503 `beta_full_today` (+ `resets_at`: ab wann es wieder geht, `Retry-After: 3600`) bekommen; neue Exporte erst ab dem Doppelten; Laufendes läuft weiter. `0` = aus (OPERATIONS.md „Tagesdeckel für Ausgaben“) |
| `CLEO_SPEND_ALERT_USD_PER_DAY` | `10` | ab hier meldet `GET /status` `spend_high`, und der GitHub-Kosten-Check nimmt dieselbe Schwelle (außer das Repo-Secret `COST_ALERT_USD_PER_DAY` nennt eine eigene). `0` = aus (der GitHub-Check prüft dann gegen 10) |
| `CLEO_MODAL_LIMIT_USD` | `42.5` | das Monatslimit bei Modal („Workspace budget“ auf modal.com/settings/usage, Guthaben mitgezählt). Nach unserer eigenen Schätzung meldet `GET /status` ab der Hälfte `modal_half` (solange vom Limit mehr verbraucht ist als vom Monat vorbei), ab 80 % `modal_high`; das Dashboard zeigt den Stand unter Kosten. Nach jeder Änderung bei Modal hier nachtragen (OPERATIONS.md „Modals Monatslimit“). `0` = aus |
| `CLEO_ENV` | leer | `production`: zählt als Produktion, auch wenn die Railway-Umgebung anders heißt (sonst: `RAILWAY_ENVIRONMENT_NAME=production`, setzt Railway selbst). Empfohlen, auf Railway setzen |

- **`GET /status`** (öffentlich, für den externen Monitor):
  `{"status":"ALL_OK","alerts":[]}` oder `{"status":"ALERT","alerts":[…]}`,
  immer 200, `Cache-Control: no-store`, nur Codes. Einrichten und was
  jeder Code heißt: OPERATIONS.md.
- **API-Doku**: In Produktion antworten `/docs`, `/redoc` und
  `/openapi.json` mit 404 (sie luden Skripte von einem CDN und Schriften
  von Google in den Browser). Log beim Start: `[api] /docs, /redoc and
  /openapi.json off (RAILWAY_ENVIRONMENT_NAME=production)`. Fehlt die
  Zeile in Produktion, `CLEO_ENV=production` setzen. Lokal und in den
  Tests bleiben sie an.
- **Ohne `ANTHROPIC_API_KEY`** steht beim Start eine ERROR-Zeile im Log
  (`[llm] ANTHROPIC_API_KEY is not set …`): Exporte kämen ohne Post-Text,
  Hashtags und Bonus-Clips. Lehnt Anthropic den Key ab (401/403), ist das
  ebenfalls ein ERROR (`[llm] ANTHROPIC KEY REJECTED …`), und der Job
  bekommt eine `processing_warnings`-Notiz (`llm_skipped:caption` …).

### 9.5 Wie viel eine Adresse und ein Konto auf einmal dürfen

Drei Grenzen, damit das Backend und die Datenbank für alle schnell bleiben.
Wer die App normal benutzt, merkt nichts davon. Eintragen musst du nichts:
Die Werte passen.

| Variable (Railway) | Default | Wirkung |
|---|---|---|
| `CLEO_MAX_REQUESTS_PER_MIN` | `3000` | so viele Anfragen in der Minute nimmt das Backend von **einer Adresse** an (die des Besuchers, `X-Real-IP`; bei IPv6 ein ganzes Netz /64), egal wofür, noch vor der Anmeldung. Das sind 20 bis 30 Leute, die hinter derselben Adresse zur selben Zeit schneiden; auf einmal dürfen auch 3000 kommen. Ist eine Adresse darüber, darf jeder, der dort angemeldet ist, noch einmal so viel für sich allein: Niemand wird davon aufgehalten, wer sonst noch hinter seiner Adresse sitzt. Alle anderen bekommen 429 `too_many_requests` mit `Retry-After`. Was jemand mitschickt, zählt mit: je 64 KB, die ankommen, wie eine Anfrage mehr. Eine Adresszeile mit mehr als 4 KB hinter dem Fragezeichen schickt keine unserer Seiten: 414. Nicht gezählt: `/health`, `/ready`, `/status`, der Webhook von Stripe und alles mit dem richtigen Admin-Token. `0` = aus |
| `CLEO_SAVE_MB_PER_MIN` | `120` | so viele MB schreibt **ein Konto** in der Minute höchstens in die Datenbank. Jedes Speichern im Editor schreibt das ganze Projekt neu: 0,1 MB bei 10 Minuten Video, 0,7 MB bei einer Stunde, höchstens 75-mal in der Minute. Darüber 429 `too_many_requests`. Alle Konten zusammen dürfen viermal so viel, darüber 503 `server_busy`. `0` = aus |
| `CLEO_READ_MB_PER_MIN` | `1200` | so viele MB liest **ein Konto** in der Minute höchstens aus seinen Projekten: beim Öffnen, beim Speichern und wenn die App nachsieht, ob sich etwas getan hat. Mehr wäre für einen allein schon der halbe Server. Wer ein Video von einer Stunde ohne Pause schneidet und es in drei Fenstern offen hat, kommt auf höchstens 590. Darüber 429 `too_many_requests`; die App wartet und fragt von selbst noch einmal. Gibt jemand die Adresse eines fertigen Videos weiter, zählt extra, was andere damit öffnen: Ihn selbst bremst es nicht. `0` = aus |

- Wird etwas abgelehnt, geht nichts verloren: Der Editor behält die
  Änderung und speichert sie kurz danach, ein Upload wartet und läuft
  weiter, und was geladen wird, kommt ein paar Sekunden später.
- Ob etwas abgelehnt wurde, zeigt **Ops inspect** unter „ceilings“
  (OPERATIONS.md, „Uploads abgelehnt?“).


## 10. Media storage (R2)

**Kurz:** Dieser Code *kann* jedes Byte eines Jobs in R2 halten
(Upload, Mezzanine `mezz.mp4`, Editor-Proxy, Vorschauen, Renders,
Thumbnail) und Renders direkt aus R2 machen (`render_r2` auf Modal).
**Von selbst ist nichts davon an.** Jeder Teil wird einzeln mit einer
Railway-Variable eingeschaltet — und genauso wieder aus. Solange keine
dieser Variablen gesetzt ist, verhält sich die App für Nutzer wie vorher:
Medien auf dem Railway-Volume, Render über den bisherigen Modal-Weg
(`render_burn_concat`), Upload per einfachem PUT.

**Wichtigste Regel:** Jeder Job merkt sich, *wo* seine Medien liegen
(Feld `media_store`: `local` oder `r2`). `CLEO_MEDIA_BACKEND` entscheidet
nur, wohin die Medien **neuer** Jobs kommen. Umschalten in beide
Richtungen ist deshalb jederzeit sicher: alte Jobs werden weiter von dort
ausgeliefert, wo sie liegen. Einzige Bedingung: **Solange es Jobs mit
Medien in R2 gibt, müssen die `R2_*`-Variablen gesetzt bleiben** (fehlen
sie, antworten deren Medien-Links mit 503, nichts wird gelöscht).

Code: `backend/storage.py` (R2-Client), `backend/media.py` (Medien-API,
Speicherort pro Job), `backend/uploads.py` (Upload-Tickets),
`backend/r2_backfill.py`, `backend/r2_setup.py`,
`web/src/lib/chunkedUpload.ts`.

### 10.1 Alle Schalter auf einen Blick (Railway → Backend-Service → Variables)

Achtung: **Jede Änderung einer Railway-Variable startet das Backend neu**
(= ein Deploy). Laufende Analysen brechen dabei ab (Minuten werden
erstattet, der Nutzer lädt neu hoch), laufende Renders gehen zurück in
den Editor. Darum Schalter nur umlegen, wenn gerade niemand hochlädt
oder rendert (Railway-Log: keine `[job …]`-Zeilen der letzten Minuten),
am besten nachts.

| Variable | Default (nicht gesetzt) | Eingeschaltet | Zurück |
|---|---|---|---|
| `CLEO_MEDIA_BACKEND` | `local`: neue Jobs auf dem Volume | `r2`: neue Jobs in R2 (ohne `R2_*` startet das Backend nicht: `[media] NOT STARTING`) | Variable löschen: neue Jobs wieder lokal, R2-Jobs bleiben in R2 |
| `CLEO_MODAL_RENDER_FN` | `render_burn_concat` (bisheriger Weg) | `render_r2`: Jobs mit Medien in R2 rendern direkt aus R2 (lokale Jobs immer auf dem alten Weg). Fehlt `render_r2` auf Modal, wird automatisch der alte Weg genommen | Variable löschen |
| `CLEO_PROXY_VIDEO` | **aus**: Editor und Projektseite spielen die fertig geschnittene Vorschau. Die Analyse macht die erste, nach einem Schnitt rechnet unser Server eine neue | `direct`: beide spielen den 720p-Proxy direkt und springen selbst über das Geschnittene; niemand rechnet eine Vorschau. **Auf dem iPhone hängt es dann an jedem Schnitt** (10.2, Schritt 6) | Variable löschen. Projekte ohne Vorschau bekommen eine, sobald jemand sie öffnet |
| `CLEO_UPLOAD_MODE` | `single`: einfacher presigned PUT wie bisher; `init`, `parts`, `sign` antworten 409 `use_single_put`; Uploads höchstens 5 GB (ein PUT nach R2 nimmt nicht mehr als 5 GiB) | `multipart`: fortsetzbare Uploads bis `CLEO_MAX_UPLOAD_GB` | Variable löschen — auch Browser mitten in einem fortgesetzten Upload wechseln dann auf den einfachen PUT (und die 5-GB-Grenze) |
| `CLEO_MEDIA_PRESIGN` | `day`: R2-Links gleich für den ganzen UTC-Tag (Browser-Cache) | `standard`: normale presigned URLs (falls R2/ein Gerät die tagesgenauen ablehnt) | Variable löschen |
| `CLEO_TMP_ROOT` | `<CLEO_WORK_ROOT>/tmp`, also **auf dem Volume** (wie bisher) | z. B. `/tmp/cleo` (Container-Platte) — erst nach Prüfung, 10.6 | Variable löschen |
| `CLEO_BACKFILL` | aus | `1`: stündlich ein paar alte Jobs nach R2 verschieben (10.5) | Variable löschen |
| `CLEO_MEDIA_ORPHAN_SWEEP` | aus | `1`: wöchentlicher Waisen-Check (10.7) | Variable löschen |
| `R2_BACKUP_BUCKET` | Postgres-Backups im Media-Bucket (`backups/pg/`) | eigener Bucket für die Backups (empfohlen, 10.2 Schritt 1) | Variable löschen |

Weitere, nur bei Bedarf: `CLEO_BACKFILL_BATCH` (5 Jobs pro Stunde),
`CLEO_BACKFILL_MBPS` (40), `CLEO_BACKFILL_MAKE_PROXY` (1; 0 = fehlende
Proxies nicht erzeugen), `CLEO_MEDIA_ORPHAN_MAX` (200 Präfixe pro Lauf),
`CLEO_MEDIA_OWNER_REARM` (nur einmalig nach Umzug/Restore, 10.7),
`CLEO_PROXY_CACHE_GB` (die Proxys und je Projekt die letzte Vorschau: 5, aber nie mehr als 40 % der Platte, auf der der
Cache liegt; was gilt, zeigt `GET /admin/capacity`), `CLEO_PROBE_WORKERS` (4),
`CLEO_MODAL_DEADLINE_S_PER_GB` (60, siehe 9.3), `CLEO_MEDIA_ROOT`
(Ordner der lokalen Medien, Default `<CLEO_WORK_ROOT>/media`),
`R2_ENDPOINT_URL` (nur Tests), `CLEO_UPLOAD_INITS_PER_HOUR` (20, bis
2026-11-30: 60:
so viele fortsetzbare Uploads darf ein Nutzer pro Stunde beginnen —
bzw. eine Adresse, wenn Accounts aus sind — die des Besuchers:
`X-Real-IP`, das Railways Edge setzt (nicht die Adresse der Verbindung, die
ein wechselnder Railway-Proxy ist); ein einfacher presigned PUT
(`/uploads/presign`) und ein `POST /jobs` mit Datei (Formular-Upload)
zählen mit;
Fortsetzen und "Nochmal"
eines gestoppten Uploads zählen nicht, ebenso wenig Uploads mit dem
Admin-Token (Kosten-Test, Last-Test); darüber 429 `too_many_uploads`,
die Web-App (v2) sagt "Zu viele Uploads in kurzer Zeit"; 0 = kein Limit),
`CLEO_DISK_MEZZ_MBPS` (40) / `CLEO_DISK_PREVIEW_MBPS` (10): die
Platz-Reservierung einer Analyse mit bekannter Länge (Upload + Mezz bei
1080p + Proxy/Vorschau, gemessen; nie mehr als `CLEO_DISK_FACTOR` × Upload,
das ohne bekannte Länge gilt; die Analyse hört bei dieser Länge + 5 s
auf, auch ohne Abrechnung), `CLEO_DISK_GUARD_S` (2: so oft prüft eine
laufende Analyse den freien Platz; unter `CLEO_MIN_FREE_GB` bricht sie
mit `server_storage_full` ab, Minuten zurück; 0 = aus),
`CLEO_PROXY_RECLAIM_MIN_AGE_S` (600: ein Editor-Proxy im Cache, der
kürzer her benutzt wurde, wird für einen Upload nicht gelöscht),
`CLEO_UPLOAD_ENTRY_TTL_S` (7200: ein
nicht freigegebener Upload-Platz verfällt danach). Ablehnungen der
Upload-Routen stehen als `upload_refused` in `job_events`;
`GET /admin/capacity` bzw. die GitHub-Action "Ops inspect" zeigt sie.

Außerhalb von Railway:
- **Modal-Secret `cleocuts-r2`** (10.2 Schritt 3, am einfachsten per
  GitHub-Action "R2 setup"): ohne es wird nur
  `render_burn_concat` deployt (die GitHub-Action prüft das selbst und
  warnt). Beim Deploy von Hand: `CLEO_MODAL_R2=1 modal deploy
  backend/modal_render.py` (mit Secret) bzw. ohne die Variable (ohne).
  Mit dem zweiten Secret `cleocuts-ai` kommt `analyze_r2` dazu (11.5;
  von Hand: `CLEO_MODAL_R2=1 CLEO_MODAL_ANALYZE=1 modal deploy …`).
- **GitHub → Settings → Secrets and variables → Actions → Variables:**
  `CLEO_MODAL_RENDER_FN` — immer denselben Wert wie auf Railway, damit
  der Modal-Check (ops-watch, geplant alle 6 h, tatsächlich etwa 2-mal am
  Tag: OPERATIONS.md) die Funktion prüft, die wirklich
  benutzt wird.

`boto3`/`botocore` sind auf eine Minor-Version gepinnt
(`backend/requirements.txt`): die tagesgenauen presigned URLs nutzen
botocore-Interna. Beim Anheben beide zusammen (OPERATIONS.md, „Pakete
anheben“), dann `pytest backend/tests/test_wp3_storage.py`.

### 10.2 Reihenfolge — Schritt für Schritt

Jeden Schritt erst machen, wenn der vorige einen Tag ohne Auffälligkeiten
lief. Nach jedem Schritt im Railway-Log die Startzeile ansehen:
`[media] new jobs' media: … ; uploads … ; render … ; proxy-video … ;
orphan sweep … ; tmp …` — sie zeigt, was gerade an ist.

**Schritt 0 — WP3-prep zuerst (Rückfall-Version).** Den Branch
`wp3-prep` mergen und deployen, mindestens 2–3 Tage laufen lassen. Er
ändert für Nutzer nichts, versteht aber die neuen Job-Felder. Er ist ab
jetzt die Version, auf die man zurückrollt (10.8). **Nie auf eine
Version vor WP3-prep zurückrollen, sobald WP3 lief** — das würde die
Medien-Felder neuer Jobs löschen.

**Schritt 1 — WP3 mergen.** Das startet drei Deploys gleichzeitig:
Railway (Backend), GitHub-Action "Deploy Modal render" und Vercel
(Website). Nichts wird eingeschaltet:
- Railway-Log: `[media] new jobs' media: local … uploads single; render
  render_burn_concat; proxy-video off; orphan sweep off`.
- GitHub → Actions → "Deploy Modal render": grün, mit der Warnung
  "render_r2 not deployed" (das Secret gibt es noch nicht) — richtig so.
- Test: ein kurzes Video hochladen, im Editor schneiden, rendern,
  herunterladen. Alles wie vorher.
Laufende Analysen während des Deploys brechen ab (erstattet) — wie bei
jedem Deploy.

**Schritt 2 + 3 ohne eigenen Rechner — GitHub-Action "R2 setup"
(empfohlen).** Sie setzt CORS und Lifecycle des Buckets (genau das JSON
aus Schritt 2, Punkt 3 und 4), legt das Modal-Secret `cleocuts-r2` an
bzw. ersetzt es und prüft danach alles (Punkt 5 und Schritt 3). Den
Bucket selbst (Punkt 1) legt sie nicht an.
1. Cloudflare → R2 → *Manage API tokens* → **zwei R2-Tokens** anlegen.
   Nach dem Anlegen zeigt Cloudflare u. a. *Access Key ID* und *Secret
   Access Key* — genau diese beiden Werte brauchen wir (nicht den
   "Token value"):
   - **Admin-Token**: Permission *Admin Read & Write*. Achtung:
     Cloudflare lässt *Admin*-Rechte **nicht auf einen Bucket
     beschränken** — dieser Token darf alle Buckets des Accounts ändern
     und löschen. Darum nur als GitHub-Secret ablegen, nirgends sonst
     (nie auf Railway/Modal). Wer mag, löscht ihn nach dem Lauf in
     Cloudflare wieder — für spätere Läufe (auch mode check) dann neu
     anlegen und die zwei Admin-Secrets ersetzen.
   - **Modal-Token**: Permission *Object Read & Write*, *Apply to
     specific buckets only* → **nur der Media-Bucket**.
2. GitHub → Repo → Settings → Secrets and variables → Actions → *New
   repository secret*, Namen exakt so:

   | Secret | Wert |
   |---|---|
   | `R2_ACCOUNT_ID` | Cloudflare Account ID (32 Zeichen, steht in R2 auf der Übersichtsseite) |
   | `R2_BUCKET` | Name des Media-Buckets — derselbe wie `R2_BUCKET` auf Railway |
   | `R2_ADMIN_ACCESS_KEY_ID` | Access Key ID des Admin-Tokens |
   | `R2_ADMIN_SECRET_ACCESS_KEY` | Secret Access Key des Admin-Tokens |
   | `R2_MODAL_ACCESS_KEY_ID` | Access Key ID des Modal-Tokens |
   | `R2_MODAL_SECRET_ACCESS_KEY` | Secret Access Key des Modal-Tokens |

   `MODAL_TOKEN_ID` und `MODAL_TOKEN_SECRET` sind schon da ("Deploy
   Modal render").
3. GitHub → Actions → **"R2 setup"** → *Run workflow* → mode **apply**
   → *Run workflow*. Grün = fertig. Rot: oben im Lauf steht, welches
   Secret fehlt oder falsch ist. Werte stehen nie im Log (das Repo ist
   öffentlich); Bucket-Name und Account ID erscheinen als `***`.
   Lifecycle-Regeln, die schon am Bucket hängen (z. B. eine
   Standard-Regel von Cloudflare), ersetzt apply — das Log nennt ihre
   IDs unter "replaced".
4. Danach **einmal** GitHub → Actions → **"Deploy Modal render"** →
   *Run workflow* (diagnose nicht ankreuzen): findet das Secret und
   deployt `render_r2` (Log: "Modal secret cleocuts-r2 found — deploying
   render_burn_concat and render_r2").

Später jederzeit prüfen: "R2 setup" mit mode **check** (ändert nichts;
nur kurz ein paar Testdateien unter `uploads/_r2check/`). Den
Railway-Token prüft die Action nicht (dessen Werte stehen nur auf
Railway). Mit der Action bleiben von Schritt 2 unten nur Punkt 1
(Bucket) und der Railway-Token aus Punkt 2; Punkt 3–5 und Schritt 3 sind
der Weg von Hand.

**Schritt 2 — R2 vorbereiten** (ändert noch nichts an der App):
1. **Bucket:** den bestehenden `R2_BUCKET` weiter nutzen (einfachste
   Variante). Einen *neuen* Bucket nur jetzt, bevor irgendein Job Medien
   in R2 hat — und dann bedenken: Uploads, die gerade laufen, und die
   Backups unter `backups/` bleiben im alten Bucket (alten Bucket nicht
   löschen). Staging bekommt **immer** einen eigenen Bucket
   (`cleocuts-media-staging`), nie den von Produktion.
   Bucket privat lassen, **r2.dev-Zugriff aus**, keine Custom Domain.
   Empfohlen zusätzlich: ein Bucket `cleocuts-backups` →
   Railway `R2_BACKUP_BUCKET=cleocuts-backups` (der Railway-Token muss
   auch diesen Bucket dürfen).
2. **Tokens** (Cloudflare → R2 → Manage API tokens):
   - Railway-Token (die vorhandenen `R2_*`): *Object Read & Write* auf
     den Media-Bucket (und den Backup-Bucket).
   - **Eigener Token für Modal**: *Object Read & Write* **nur auf den
     Media-Bucket** — so kann Modal die Datenbank-Backups nicht lesen.
   - Ein Admin-Token für CORS und Lifecycle — nur als GitHub-Secret für
     "R2 setup" (oben) oder auf dem eigenen Rechner, nie deployen.
3. **CORS** (Bucket → Settings → CORS policy). `python -m
   backend.r2_setup --print-config` druckt das JSON (im Dashboard nur
   die Liste in `CORSRules` einfügen):
   ```json
   {"CORSRules":[{"AllowedOrigins":["https://cleocuts.com","https://www.cleocuts.com"],
     "AllowedMethods":["GET","HEAD","PUT"],"AllowedHeaders":["content-type","range"],
     "ExposeHeaders":["ETag","Content-Length","Content-Range","Accept-Ranges"],"MaxAgeSeconds":7200}]}
   ```
   Staging zusätzlich die Vercel-Preview-Origin(s), `http://localhost:3000`,
   `http://localhost:3123`. `<video>`, `<img>` und Download-Links brauchen
   kein CORS. CORS brauchen die Upload-PUTs und das Sichern über das
   Teilen-Menü: „Video sichern“ in der Vorschau (iPhone/iPad) und „In
   Fotos sichern / Teilen…“ im Export-Blatt des Editors (Touch-Geräte,
   deren Browser Dateien teilen kann, auch Android). Beide holen die
   Datei per `fetch()` direkt von der presigned URL, die
   `GET /jobs/{id}/download?as=url` nennt (einem `fetch()` durch die 307
   von `/download` schickt der Browser `Origin: null`, das der Bucket
   ablehnt). `GET` muss deshalb in `AllowedMethods` bleiben;
   `--check --origin` prüft es (Punkt 5).
4. **Lifecycle** (Bucket → Settings → Object lifecycle rules, oder
   `aws s3api put-bucket-lifecycle-configuration … --lifecycle-configuration
   file://lifecycle.json`):
   ```json
   {"Rules":[
    {"ID":"uploads-expire-9d","Status":"Enabled","Filter":{"Prefix":"uploads/"},"Expiration":{"Days":9}},
    {"ID":"uploads-abort-mpu-8d","Status":"Enabled","Filter":{"Prefix":"uploads/"},"AbortIncompleteMultipartUpload":{"DaysAfterInitiation":8}},
    {"ID":"jobs-abort-mpu-2d","Status":"Enabled","Filter":{"Prefix":"jobs/"},"AbortIncompleteMultipartUpload":{"DaysAfterInitiation":2}}]}
   ```
   Ein abgebrochener Upload lässt sich so **7 Tage** lang fortsetzen: Das
   Backend liest diese Regeln (alle 6 h) und gibt Upload-Tickets nie
   länger, als der Bucket die Teile behält (`[upload] resumable for … h`
   im Log; Regeln nicht lesbar → 23 h wie bisher). Mit den alten Regeln
   (2 d / 1 d) bleibt es bei 23 h, bis die neuen angewendet sind
   (Workflow "R2 setup", mode=apply).
   **Keine** Alters-Regel auf `jobs/` (R2 zählt das Objektalter, die
   Aufbewahrung die Untätigkeit bzw. den Upload und den letzten Export,
   Abschnitt 14 — Projekte verlören sonst ihre Medien). Gelöscht wird
   über die Warteschlange `media_gc` (10.7).
5. **Prüfen** (auf dem eigenen Rechner mit den Railway-`R2_*`-Werten als
   Env-Vars, oder in der Railway-Shell):
   `python -m backend.r2_setup --check --origin https://cleocuts.com`.
   Muss **"all checks passed"** melden. Geprüft werden: Bucket erreichbar,
   put/get/Range/delete, ein 70-MiB-Upload und -Download (der Weg, den
   jede Mezzanine und jeder Render nimmt), Multipart über presigned
   Part-URLs (ein PUT mit falscher Länge muss abgelehnt werden),
   presigned GET von heute und gestern 00:00Z, die Lifecycle-Regeln für
   `uploads/`, der CORS-Preflight der Upload-PUTs und ein `GET` mit
   dieser `Origin` auf eine presigned Download-URL (so holen „Video
   sichern“ und „In Fotos sichern / Teilen…“ die Datei: `CORS GET from …
   (Video sichern)`). Darf der Token die Lifecycle-Regeln
   nicht lesen: im Dashboard nachsehen und mit `--skip-lifecycle`
   wiederholen.

**Schritt 3 — Modal-Secret anlegen, `render_r2` deployen** (wird noch
nicht benutzt):
```
modal secret create cleocuts-r2 R2_ACCOUNT_ID=… R2_ACCESS_KEY_ID=<Modal-Token> \
    R2_SECRET_ACCESS_KEY=<Modal-Token> R2_BUCKET=<derselbe Bucket wie Railway>
```
Dann GitHub → Actions → "Deploy Modal render" → **Run workflow**
(diagnose nicht ankreuzen). Im Log: "Modal secret cleocuts-r2 found —
deploying render_burn_concat and render_r2". Der Bucket-Name muss exakt
dem auf Railway entsprechen (`render_r2` bricht sonst mit "bucket
mismatch" ab und der Render geht zurück in den Editor).

**Schritt 4 — neue Jobs nach R2:** Railway `CLEO_MEDIA_BACKEND=r2`.
Log: `[media] new jobs' media: r2 (bucket …)`. Test: neues Video
hochladen → Editor → Vorschau spielt, Rendern, Download öffnet (die Links
sind jetzt Weiterleitungen nach R2). Alte Projekte weiter öffnen und
herunterladen — sie kommen weiter vom Volume. Renders laufen noch über
den alten Weg (die Mezzanine geht über Railway zu Modal).

**Schritt 5 — Renders direkt aus R2:** Railway
`CLEO_MODAL_RENDER_FN=render_r2` **und** dieselbe GitHub-Variable (10.1).
Log eines Renders: `[modal] render_r2 complete for job …`. Steht dort
`render_r2 is not deployed … rendering on the volume path`, fehlt
Schritt 3 — die Renders funktionieren trotzdem.

**Schritt 6 — Editor spielt den Proxy: auslassen.** Ohne
`CLEO_PROXY_VIDEO` spielen Editor und Projektseite die Vorschau: eine
Datei, in der die Schnitte schon drin sind. Sie läuft auf jedem Gerät
durch, Bild und Ton.
Vom 25. bis 26. Dezember 2026 war es umgekehrt: Beide spielten den Proxy
und sprangen selbst über das Geschnittene. Damit ist ein Schnitt im
Editor sofort zu sehen, und niemand rechnet eine Vorschau. Auf dem iPhone
blieb das Video aber an jedem Schnitt kurz hängen, und der Ton hatte dort
Lücken. Eine `1`, die früher auf Railway stand, schaltet das nicht mehr
ein; erst `CLEO_PROXY_VIDEO=direct` tut es. Der Proxy eines Videos mit
mehr als 30 Bildern pro Sekunde hat dann nur jedes zweite Bild (bei 120
jedes vierte). Die Modal-Analyse bekommt den Wert mit jedem Aufruf von
der API.
Wer es wieder versucht: auf einem echten iPhone ein Video mit vielen
Schnitten ansehen, im Editor und auf der Projektseite. Es darf an keinem
Schnitt stocken.

**Schritt 7 — fortsetzbare Uploads:** Railway
`CLEO_UPLOAD_MODE=multipart`. 48 h lang die `[upload] …`-Zeilen im Log
beobachten. Test: großes Video hochladen, bei ~50 % WLAN aus, wieder an →
setzt fort.

**Schritt 8 — alte Jobs umziehen** (Backfill, 10.5).

**Schritt 9 (optional) — Waisen-Check:** `CLEO_MEDIA_ORPHAN_SWEEP=1`
(10.7). Erst nach dem Backfill.

**Schritt 10 (optional, später) — Arbeitsordner auf die
Container-Platte:** 10.6.

### 10.3 Staging (vor Schritt 4–7 in Produktion)

Eigener Bucket, alle Schritte oben dort zuerst. Dann ein Burst (20
Uploads in 60 s mit mehreren GB: POST /jobs p95 < 1,5 s, kein ENOSPC)
und die Geräte-Checkliste (iOS Safari 17/18, Android Chrome: 2-GB-4K-HEVC
aus Fotos mit Flugmodus bei ~50 % → setzt fort; Tab beendet + Datei neu
gewählt → setzt fort; Proxy-Wiedergabe und Springen im Editor über die
Weiterleitung; Download öffnet).

### 10.4 Was jeder Schalter im Fehlerfall tut (Kurzfassung)

- **Uploads machen Ärger:** `CLEO_UPLOAD_MODE` löschen. (Neustart →
  laufende Analysen brechen ab und werden erstattet; es gibt keinen
  Schalter "ohne Neustart".) Danach gilt für Uploads höchstens 5 GB,
  auch wenn `CLEO_MAX_UPLOAD_GB` mehr erlaubt (`GET /config` meldet
  dann 5 GB, `/uploads/presign` lehnt mehr mit 413 ab).
- **Editor-Wiedergabe macht Ärger:** `CLEO_PROXY_VIDEO` löschen, falls es
  auf `direct` steht. Nach einem Schnitt macht unser Server eine neue
  Vorschau, zwei zugleich für alle (`CLEO_REBUILD_WORKERS`): Er kopiert
  sie aus der vorigen und rechnet nur die Stellen neu, an denen sich
  etwas geändert hat (`backend/recut.py`; im Log `[preview] recut`, oder
  `made whole` mit dem Grund). `CLEO_RECUT=0` rechnet sie wieder jedes
  Mal ganz. Bei Problemen mit R2-Links allgemein zusätzlich `CLEO_MEDIA_PRESIGN=standard`.
- **Renders aus R2 machen Ärger:** `CLEO_MODAL_RENDER_FN` löschen → alter
  Weg. Achtung: der alte Weg (`render_burn_concat`) macht nur **zwei
  Exporte zugleich** statt 40 (11.1) und hat auf Modal ein hartes Limit
  von **30 min pro Render** (`render_r2`: 60 min) — sehr lange Videos,
  die mit `render_r2` gingen, brechen dort mit `render_timeout` ab.
- **R2 selbst macht Ärger:** `CLEO_MEDIA_BACKEND` löschen → neue Jobs
  wieder aufs Volume. Jobs, die schon in R2 sind, brauchen R2 weiterhin
  (`R2_*` **nicht** löschen).

### 10.5 Backfill (Jobs vom Volume nach R2)

Verschiebt **alte Jobs** (von vor WP3, nur lokale Dateien) und **Jobs,
die mit `CLEO_MEDIA_BACKEND` = local angelegt wurden**, nach R2. Braucht
nur die `R2_*`-Variablen (unabhängig von `CLEO_MEDIA_BACKEND`). In der
Railway-Shell (Service → Shell) oder mit `railway run`:

```
python -m backend.r2_backfill --dry-run          # was, wie viel, ~Egress
python -m backend.r2_backfill                    # für echt (--limit N, --job ID,
                                                 #  --max-mbps 40)
```

Pro Job (neueste zuerst, laufende übersprungen): alles hochladen, per
HEAD gegen die lokale Größe prüfen, dann **in einem Schritt** am Job
setzen — gegen den Job, wie er *jetzt* ist: Hat der Nutzer ihn in der
Zwischenzeit bearbeitet, gewinnt seine Änderung (neue Vorschau,
Zeitstempel für die Aufbewahrung); der Backfill setzt nur, was noch
fehlt, und nicht mehr gebrauchte Kopien (alte Vorschau-Version) werden
einen Tag später gelöscht. Ein verschobener Job ("keyed-local") wird
ganz oder gar nicht umgestellt (sonst "skipped", der nächste Lauf macht
ihn). Danach liefert R2 aus; die lokale Kopie eines verschobenen Jobs
wird einen Tag später gelöscht. Ein Proxy, der sich nicht erzeugen
lässt, wird gemerkt und nicht jede Stunde neu versucht ("skipped: proxy
could not be made"; der Editor spielt dann die Vorschau). Idempotent:
ein zweiter Lauf tut nichts. Am Ende eine Zusammenfassung mit
`local_only_left` — **Ziel: 0**. Alternativ `CLEO_BACKFILL=1`: der
stündliche Loop erledigt es in kleinen Portionen (danach wieder
entfernen). Grob 5 GB insgesamt ≈ $0,25 Railway-Egress.

Frühestens **7 Tage später** die lokalen Dateien der alten Jobs löschen:

```
python -m backend.r2_backfill --delete-local --dry-run
python -m backend.r2_backfill --delete-local
```

Löscht nur bei Jobs, für die der Backfill nichts mehr zu tun hat und bei
denen **jede** zu löschende Datei eine Kopie in R2 hat, die per HEAD mit
der gespeicherten Größe bestätigt ist (sonst "skipped" mit Grund). Die
Pfade am Job werden zuerst geleert (nur wenn sich der Job nicht geändert
hat), erst danach werden die Dateien gelöscht. Das Volume selbst fällt
erst in WP6 weg.

### 10.6 Arbeitsordner (`CLEO_TMP_ROOT`)

Analysen arbeiten in `CLEO_TMP_ROOT/jobs/{id}` (mehrere GB pro großem
Upload), dazu der Proxy-Cache und kleine Uploads auf dem Weg nach R2.
Default ist `<CLEO_WORK_ROOT>/tmp` auf dem Volume — dort, wo die Analyse
vorher auch lief, und dort misst die Platz-Prüfung (507
`server_storage_full`) richtig. Auf die Container-Platte (`/tmp/cleo`)
erst umstellen, wenn in der Railway-Shell `df -h /tmp` genug Platz für
mehrere gleichzeitige Analysen zeigt (≥ 3,5 × die größte erlaubte
Upload-Größe × `CLEO_MAX_ANALYZE` + 1 GB; bei 10 GB und 2 Analysen
also rund 71 GB). Vorsicht: auf der
Container-Platte meldet `df` evtl. den Platz des Hosts, nicht das Limit
des Plans. Das gilt nur für Analysen auf Railway selbst: mit
`CLEO_EXECUTOR_INGEST=modal` (11.5) lädt Railway den Upload nie herunter.

### 10.7 Betrieb

- **Löschen ist eine Warteschlange** (Tabelle `media_gc`, mit Speicherort
  pro Zeile): Projekt löschen / Aufbewahrung abgelaufen → `jobs/{id}/`
  und der Upload werden sofort versucht, sonst später erneut — jeder
  Fehlschlag verschiebt den nächsten Versuch (5 min, 10 min, 20 min, …
  höchstens 6 h), damit eine hängende Zeile die anderen nicht blockiert.
  Überholte Renders (`r{g}/`) und Vorschau-Versionen erst nach 24 h, die
  Teil-Ergebnisse eines fehlgeschlagenen Renders erst nach gut einer
  Stunde (ein Modal-Aufruf könnte noch schreiben). Log `[media] deleted …`;
  nach 10 Fehlschlägen **`[media] GC STUCK — …`** (Fehler-Level, Sentry).
- **Nur erlaubte Keys werden gelöscht:** `jobs/<id>/`, `jobs/<id>/r<n>/`,
  `jobs/<id>/preview/v<n>.mp4`, `jobs/<id>/source.<ext>` und
  `uploads/[<user>/]<uuid>.<ext>`. Alles andere (z. B. `jobs/`,
  `uploads/`, `backups/`) wird abgelehnt und geloggt. `jobs/<id>/edit/`
  ist kein Ordner, sondern der Auftrag aus Abschnitt 14: alles außerhalb
  von `r<n>/`, worauf das Projekt nicht mehr zeigt.
- **Waisen-Check (nur mit `CLEO_MEDIA_ORPHAN_SWEEP=1`, wöchentlich,
  frühestens eine Woche nach dem Einschalten):** `jobs/{id}/`-Präfixe
  ohne Job-Zeile in *dieser* Datenbank, deren neuestes Objekt > 2 Tage
  alt ist, kommen in `media_gc` (höchstens `CLEO_MEDIA_ORPHAN_MAX` pro
  Lauf). Schutz: im Bucket liegt `jobs/.owner` mit der ID dieser
  Datenbank. Beim ersten Lauf wird sie nur geschrieben, wenn jedes
  vorhandene Präfix einen Job hat; passt sie nicht (anderes Deployment,
  Entwickler-Rechner mit der Prod-`.env`), löscht der Check **nichts**
  und loggt `ORPHAN SWEEP REFUSED`. Die ID steht in `meta` und wird von
  jeder Kopie der Datenbank mitkopiert — deshalb ist sie zusätzlich an
  *diese* Datenbank gebunden (Postgres: Cluster-`system_identifier` +
  Datenbank-OID; SQLite: die Datei; dazu `RAILWAY_ENVIRONMENT_ID`). Eine
  geklonte Datenbank (Staging aus Prod geklont), ein in eine neue
  Datenbank zurückgespieltes Backup (`pg_backup restore`, der Dump
  enthält die Bindung nicht) und der Umzug SQLite→Postgres verweigern
  deshalb ebenfalls (`ORPHAN SWEEP REFUSED: this database is not where
  its media owner id was made …`). **Nicht** erkannt wird eine Kopie, die
  dieselbe Datenbank *an Ort und Stelle* überschreibt (Railway-Volume-
  Backup derselben Postgres-Instanz, SQLite-Datei per `cp` über die alte
  kopiert): vor so einer Wiederherstellung `CLEO_MEDIA_ORPHAN_SWEEP`
  löschen — sonst löscht der nächste Lauf die Medien der Jobs, die nach
  dem Backup entstanden sind. Grundsätzlich: Staging nie mit dem
  Prod-Bucket und `CLEO_MEDIA_ORPHAN_SWEEP=1` betreiben.
  Nach einem Umzug oder Restore *der Produktion* (und nur dort, wenn
  keine Job-Zeilen fehlen): den im Log genannten Wert einmal als
  `CLEO_MEDIA_OWNER_REARM=<wert>` setzen, Log `orphan sweep re-armed`
  abwarten, Variable wieder löschen. Meldet er `REFUSED` in Produktion
  ohne erkennbaren Grund: Variable löschen und nachsehen, nicht die Marke
  überschreiben.
- `media_gc` ist Teil der Postgres-Backups und des SQLite→Postgres-Umzugs.
- **Lifecycle-Regeln für `uploads/`** prüft das Backend einmal am Tag
  selbst (mit `R2_*`): fehlen sie, steht im Log **`[media] R2 LIFECYCLE
  MISSING`** (Fehler-Level) — dann bleiben abgebrochene Uploads für
  immer liegen; 10.2 Schritt 4 nachholen. Darf der Token sie nicht lesen,
  steht dort nur ein Hinweis.
- **Videos ohne Längenangabe** (Bildschirmaufnahmen als "Streaming"-WebM,
  der Browser kennt die Länge auch nicht): werden angenommen; die Analyse
  misst die Länge zuerst selbst. Zu lang → Fehler "video_too_long", mit
  Abrechnung: erst dann abgebucht, zu wenig Minuten → "quota_exceeded" —
  in beiden Fällen wird nichts transkribiert und der Upload gelöscht.
  Jede Analyse hört spätestens bei der Längengrenze ihrer Klasse auf
  (nächster Punkt).
- **Längengrenze nach Bildformat** (`backend/length_cap.py`): „leichte"
  Videos — kurze Seite höchstens 1080 px und höchstens 30 Bilder/s (auf
  ganze Zahl gerundet, 29,97 zählt als 30; hochkant wie quer) — dürfen
  `CLEO_MAX_MINUTES_LIGHT` Minuten lang sein (Standard 60), alle anderen
  (4K, 1440p, 50/60 fps) und jedes Video, dessen Größe oder Bildrate
  unbekannt ist, `CLEO_MAX_MINUTES` (Standard 30). Wird nur
  `CLEO_MAX_MINUTES` unter 30 gesetzt, gilt das als Bremse für beide.
  `<= 0` = keine Grenze für diese Klasse. Die Klasse
  bestimmt `POST /jobs` aus dem Header-Probe des Uploads (ffprobe: Breite,
  Höhe, Bildraten) und merkt sie sich im Job; Analyse-Schranke,
  `_max_seconds`, Modal-Deadline und Groq-Schätzung folgen ihr. Vor dem
  Upload urteilen `/uploads/presign` und `/uploads/multipart/init` nach
  dem, was der Browser gelesen hat (`width`, `height`, `fps` neben
  `duration`); fehlt das, gilt die schwere Grenze. Die Ablehnung bleibt
  `video_too_long`, `max_minutes` ist die Grenze, die galt.
  `GET /admin/capacity` zeigt beide Werte. Als Bildrate zählt die, die
  der Mezz der Analyse bekommt: bei stoßweisem VFR (etwa eine
  Bildschirmaufnahme auf einem 90-Hz-Display, im Schnitt 28 Bilder/s)
  die echte Rate (90), nicht der Durchschnitt — `POST /jobs` kann dann
  strenger urteilen als der Browser, nie umgekehrt. Liest der
  Header-Probe von `POST /jobs` gar nichts (Timeout, Netzfehler) und
  unterscheiden sich die Grenzen, bleibt die Klasse offen: abgelehnt
  (und gelöscht) wird nur, was für beide Grenzen zu lang ist, bis dahin
  gilt die größere; die Analyse liest das Bild an ihrer eigenen Kopie
  (auf Railway oder im Modal-Container, der es mit der gemessenen Länge
  meldet) und wendet die Grenze der Klasse an.
- **Grenzen fürs Web (UX5)**: das Frontend liest `CLEO_MAX_UPLOAD_GB`
  (Standard 10), `CLEO_MAX_MINUTES` (Standard 30; `limits.max_seconds`),
  `CLEO_MAX_MINUTES_LIGHT` (Standard 60) mit der Regel (`limits.light`: `max_seconds`,
  `max_short_side`, `max_fps`) und `CLEO_MIN_SECONDS`
  (Standard 3; `0` = aus) über
  `GET /config` — keine `NEXT_PUBLIC_MAX_*`-Variablen und kein Web-Build
  mehr nötig, wenn sie sich ändern. Mehr als 5 GB gehen nur mit
  `CLEO_UPLOAD_MODE=multipart` (sonst ein einziger PUT nach R2, höchstens
  5 GiB): ohne den Schalter meldet `GET /config` höchstens 5 GB. 10 GB
  sind sicher, solange Analysen auf Modal laufen
  (`CLEO_EXECUTOR_INGEST=modal`, 11.5): Railway lädt den Upload dann nie
  herunter (nur HEAD und ein Header-Probe über eine presigned URL), die
  Analyse hat auf Modal 512 GiB Platte (Spitze ≈ 3,5 × Upload).
  Analysen auf Railway selbst (ohne Modal) brauchen 3,5 × die Upload-Größe
  auf dem Volume: dort `CLEO_MAX_UPLOAD_GB` passend kleiner setzen. Audiodateien (`no_video`), Videos ohne
  Ton (`no_audio`) und Clips unter `CLEO_MIN_SECONDS` (`video_too_short`)
  lehnt `POST /jobs` vor jeder Abbuchung ab, ebenso eine Datei in R2, in
  deren ersten Bytes der Header-Probe zweimal kein Video-Format erkennt
  (`unreadable_video`: ein PDF, ein Text, ein Foto; ein MP4, dessen `moov`
  am Ende nicht gelesen werden konnte, gilt nie als solche). Video-Formate
  sind die, die Handys, Kameras und Bildschirmrekorder schreiben (Liste
  `UPLOAD_FORMATS` in `src/ffmpeg_utils.py`); es zählt der Inhalt der
  Datei, nicht ihr Name. Das größte Bild: 36 Millionen Pixel je Bild und
  1,3 Milliarden je Sekunde (`MAX_PIXELS`, `MAX_PIXELS_PER_S` in
  `backend/length_cap.py`). 8K mit 30 und 4K mit 120 Bildern je Sekunde
  gehen; mehr nehmen Handys und Kameras kaum auf. Darüber kommt 413
  `picture_too_large`: schon beim Start des Uploads, wenn der Browser es
  in der Datei gelesen hat (`limits.picture` in `GET /config`), sonst bei
  `POST /jobs`; die Analyse sieht an ihrer eigenen Kopie noch einmal nach,
  vor der Abbuchung. Ist ein einzelnes Bild klein genug und nur die
  Bildrate zu hoch, steht in der Antwort auch `max_fps`, die höchste
  übliche Bildrate, die in dieser Größe geht, und der Text nennt sie. Der
  Header-Probe auf Railway hat höchstens 800 MB Speicher; braucht eine
  Datei mehr, endet nur er, und die Analyse entscheidet. Leere Dateien
  (0 Byte) bekommen 400 `empty_file` (vorher 413 `file_too_large`). Eine
  Datei, die der Probe nicht lesen konnte und die ffmpeg dann ungültig
  nennt („Invalid data found …“ / „moov atom not found“), endet ohne
  neuen Versuch als `unreadable_video`; andere ffmpeg-Fehler bekommen
  wie bisher neue Versuche.
- `GET /admin/costs`: Speicher aus `media_bytes` der Jobs (R2-Preis für
  R2-Jobs), plus alte lokale Dateien.

### 10.8 Rollback

- **Einzelne Teile:** die Variable löschen (10.1, 10.4). Das ist immer
  der erste Weg.
- **Code:** nur auf **WP3-prep** zurückrollen (Railway → Deployments →
  der WP3-prep-Deploy → Redeploy), **nie weiter zurück**. Unter WP3-prep
  bleiben Jobs mit Medien in R2 (oder unter den neuen lokalen Keys)
  erhalten, zeigen aber "nicht verfügbar" (409 `media_unavailable`) und
  können nicht gelöscht werden, bis wieder vorwärts deployt wird. Ein
  Rollback hinter WP3-prep löscht die Medien-Felder dieser Jobs
  endgültig.
- **Website mit zurückrollen:** Vercel → Deployments → den Deploy von vor
  dem WP3-Merge → "Promote to Production" — Backend und Website immer
  zusammen (die neue Website wartet bei alten Backends zu kurz auf große
  Uploads).
- **Modal:** der alte `render_burn_concat` bleibt immer deployt; nichts
  zu tun.

### 10.9 Kosten (R2: $0,015/GB-Monat, Class A $4,50/M, Class B $0,36/M, Egress frei; gratis: 10 GB, 1 M A, 10 M B pro Monat)

Pro 2-Minuten-SmartCam-Job ≈ 0,51 GB gespeichert (Mezzanine 318 MB,
Renders 90, Proxy ≈ 20, Vorschau 19, Hooks ≤ 83) ≈ $0,0077/Monat;
≈ 40 Class-A- und 300–600 Class-B-Operationen < $0,0005. Der Railway-Egress
für Wiedergabe und Downloads (≈ 0,35 GB pro Videominute) entfällt; die
Analyse läuft in WP3 noch auf Railway (≈ 0,6 GB Egress pro 2-min-Job
beim Hochladen der Ergebnisse, ≈ $0,03).

| Videominuten / Monat | Speicher (schlank, §13) | Class A | Class B | gesamt |
|---|---|---|---|---|
| 1.000 | $3,7 ($2,1) | gratis | gratis | ≈ $4 |
| 10.000 | $38 ($22) | gratis (≈ 0,2 M) | gratis (≈ 2,5 M) | ≈ $38 |
| 100.000 | $383 ($225) | ≈ $5 | ≈ $5 | ≈ $390 |

### 10.10 Key-Layout

```
uploads/{user}/{uuid32}{ext}   Browser-Upload (ohne Accounts: uploads/{uuid32}{ext})
jobs/{id}/source{ext}          Quelle, die nicht über uploads/ kam (Legacy-Upload ≤ 100 MB, Backfill)
jobs/{id}/mezz.mp4             Render-Quelle (normalisiert bzw. SmartCam; 1-s-GOP, +faststart)
jobs/{id}/proxy.mp4            ≤ 720p-Proxy der Mezzanine, gleiche Zeitachse (aus ihm entstehen die Vorschauen)
jobs/{id}/preview/v{n}.mp4     serverseitige Schnitt-Vorschau, Version n
jobs/{id}/r{g}/primary.mp4     Render-Generation g = 1, 2, … (nie wiederverwendet)
jobs/{id}/r{g}/{fmt}.mp4       weitere Formate (":"→"x", z. B. 16x9.mp4); gleiche Größe wie
                               primary → derselbe Key
jobs/{id}/r{g}/hook_{k}.mp4    Hook-Clips
jobs/{id}/r{g}/thumb.jpg       Thumbnail
backups/pg/…                   Postgres-Backups (8.4; mit R2_BACKUP_BUCKET in dessen Bucket),
                               von nichts hier berührt (die Lösch-Warteschlange nimmt nur
                               jobs/<id>/… und uploads/…-Keys, siehe 10.7)
jobs/.owner                    Besitzer-Marke für den Waisen-Check (10.7)
```

Keys sind unveränderlich: ein Key, auf den ein Job zeigt, wird nie
überschrieben; eine neue Version bekommt einen neuen Key (daher
`Cache-Control: private, max-age=31536000, immutable` auf allen Objekten
unter `jobs/`).

## 11. Task-Warteschlange (WP4)

**Kurz:** Mit `CLEO_TASK_QUEUE=1` laufen Analysen und Renders nicht mehr
als Threads, die mit dem Prozess sterben, sondern als **dauerhafte
Tasks in der Datenbank** (Tabelle `tasks`, gleiche Transaktion wie der
Job). Ein **Leader** — genau ein Prozess, per Postgres-Advisory-Lock
gewählt (auf SQLite: der eine Prozess) — verteilt sie an den
**`local`-Executor** (Threads desselben Prozesses, also dieselbe
Maschine und derselbe Code wie bisher), holt verlorene Arbeit zurück
(**Reaper**: Lease ohne Heartbeat → neuer Versuch mit Backoff) und
schließt fertige/fehlgeschlagene Tasks ab (**Finalizer**: Job-Status,
Erstattung/True-up, Medien-GC, Metrik-Event). Ein Deploy oder Absturz
mitten in einer Analyse oder einem Render verliert den Job nicht mehr:
er läuft nach dem Neustart erneut (höchstens 3 gezählte Versuche, danach
Fehler + Erstattung bzw. zurück in den Editor wie heute). Was der alte
Server in der Hand hatte, beginnt der neue nach etwa einer Minute von
vorn. Ein Deploy kostet dabei keinen Versuch (die ersten drei eines
Videos), ein Absturz schon; nach dem ersten wartet es wieder auf Lease und
Schonfrist, damit ein Server, der ständig abstürzt, kein Video aufgibt.

**Nach dem Merge ist die Queue aus** (Phase P0): ohne die Variable läuft
exakt der bisherige Weg (WP1). Für Nutzer ändert sich auch mit Queue
nichts sichtbar: gleiche Status, `queued` + `queue_position`, gleiche
Ablehnungen (429 `too_many_active_jobs`, 503 `server_busy` +
Retry-After, 507, 413). Einziger Unterschied: ein frisch hochgeladener
Job steht sofort auf `processing` / `queued` statt kurz auf `pending`.

Code: `backend/taskq.py` (Schalter, Regeln), `backend/leader.py`
(Leader, Dispatcher, Reaper, Finalizer), `backend/worker.py` (ein
Versuch eines Tasks), `backend/pg_tasks.py` / `backend/jobs.py`
(`PgTaskStore` / `SqliteTaskStore`), Schema-Migration v5
(`tasks`, `provider_state`, `queue_positions`).

### 11.1 Schalter (Railway → Backend-Service → Variables)

| Variable | Default | Bedeutung |
|---|---|---|
| `CLEO_TASK_QUEUE` | aus | `1`: Task-Warteschlange an (dieser Abschnitt). Löschen = zurück zu WP1 |
| `CLEO_EXECUTOR_INGEST` | `local` (auch wenn `MODAL_TOKEN_ID` gesetzt ist) | `modal`: Analysen laufen auf Modal statt auf Railway (Phase P1, **11.5**). Braucht `CLEO_TASK_QUEUE=1`, `CLEO_MEDIA_BACKEND=r2` und `MODAL_TOKEN_ID` — sonst startet das Backend nicht (`[queue] NOT STARTING`); ohne `CLEO_TASK_QUEUE` wird es ignoriert (Log-Hinweis) |
| `CLEO_EXECUTOR_RENDER` | `local` | `modal` gibt es für Renders nicht (sie laufen schon vom `local`-Executor aus auf Modal, `CLEO_MODAL_RENDER_FN`) — gesetzt startet das Backend nicht |
| `CLEO_MAX_RUNNING_INGEST` | `CLEO_MAX_ANALYZE`, sonst 2; mit `CLEO_EXECUTOR_INGEST=modal`: **40** | gleichzeitige Analysen (wie bisher `CLEO_MAX_ANALYZE`; mit Modal brauchen sie hier weder Platte noch CPU) |
| `CLEO_MAX_RUNNING_RENDER` | `CLEO_MAX_RENDER`, sonst **40** mit `CLEO_MODAL_RENDER_FN=render_r2` (10.1), 4 mit Modal ohne render_r2, 2 ohne Modal | gleichzeitige Exporte. Mit render_r2 liest und schreibt Modal selbst, Railway wartet nur. Exporte, deren Dateien über Railways Platte laufen (der alte Weg, render_r2 fehlt, Render auf Railway), sind immer nur zu zweit dran, die übrigen warten |
| `CLEO_SOCIAL_WORKERS` | 16 (ohne Warteschlange 4) | so viele Post-Texte schreibt Claude gleichzeitig; ein Export wartet höchstens 75 s auf seinen und kommt sonst ohne |
| `CLEO_MAX_QUEUE` | 20; mit `CLEO_EXECUTOR_INGEST=modal`: **500** | wartende Analysen, danach 503 `server_busy` (wie bisher) |
| `CLEO_MAX_ACTIVE_PER_USER` | 2 | laufende Jobs pro **angemeldetem** Konto, danach 429 (wie bisher). Die AGB nennen die Zahl (`backend/terms_text.py`, „Gleichzeitig“): nur zusammen mit ihnen ändern; für anonyme Besucher gilt keins (bewusst, OPERATIONS.md „Tagesdeckel für Ausgaben“) |
| `CLEO_TASK_MAX_ATTEMPTS` | 3 | gezählte Versuche (verlorene Lease, Infrastruktur-Fehler) |
| `CLEO_TASK_RETRY_BACKOFF_S` | `30,120,600` | Wartezeit vor Versuch 2, 3, … |
| `CLEO_TASK_LEASE_S` / `CLEO_TASK_HEARTBEAT_S` | 180 / 30 | ohne Heartbeat so lange → Reaper holt den Task zurück |
| `CLEO_START_TIMEOUT_S` | 300 | verteilt, aber von keinem Worker übernommen → zurück |
| `CLEO_REAPER_GRACE_S` | 200 | nach Übernahme der Führung so lange nichts zurückholen (laufende Worker bekommen eine volle Lease). Ausnahme: was der Server davor in der Hand hatte, sobald ein Heartbeat fehlt |
| `CLEO_PRIORITY_OFFSETS_S` | `{"studio":-120,"pro":-60,"starter":0,"service":600}` | Vorrang als Zeitgutschrift (Kosten-/Lasttests weichen 10 min) |
| `CLEO_EARS` | `own`, wo die Analysen auf Modal laufen, sonst `groq` | wer Gesprochenes aufschreibt: `own` = unsere eigene Spracherkennung auf Modal, Groq springt ein; `groq` = Groq (**11.6**) |
| `CLEO_GROQ_ASH_BUDGET` | 160000 | geschätzte Groq-Audio-Sekunden pro Stunde, darüber warten Analysen. Ein Video zählt so viel, wie es lang ist. Gilt nicht mit `CLEO_EARS=own` |
| `CLEO_PROVIDER_HOLD_S` | 7200 | so lange wartet eine Analyse, wenn Groq oder Modal nichts annimmt oder die Platte voll ist, dann Fehler + Erstattung. Gezählt ab dem Beginn des Ausfalls (kam das Video später: ab dem Upload) und bis der Dienst wieder ein Video bedient hat, bis zu 20 min länger, solange gerade eines nachfragt; die Zeit in der eigenen Schlange zählt nicht |
| `CLEO_RENDER_HOLD_S` | 1800 | dasselbe für einen Export, wenn Modal nichts annimmt, dann zurück in den Editor (`render_unavailable`) |
| `CLEO_LLM_HOLD_S` | 1800 | so lange wartet eine Analyse bei Anthropic-Ausgabenlimit, dann läuft sie ohne LLM-Schritte weiter (mit `processing_warnings`) |
| `CLEO_LLM_OUTAGE_POLICY` | `hold` | `degrade`: bei Anthropic-Ausgabenlimit sofort ohne LLM-Schritte weiter (mit `processing_warnings`) |
| `CLEO_PROVIDER_RETRY_MIN_S` | 60 | Wartezeit nach dem ersten Provider-Fehler; danach doppelt, höchstens viermal so lang |
| `DATABASE_DIRECT_URL` | = `DATABASE_URL` | nur falls `DATABASE_URL` über einen Transaction-Pooler geht: direkte URL für den Leader-Lock |
| `CLEO_FAULT_GROQ_429` | aus | nur Staging/Tests: `1` bzw. `0.2` = jede bzw. jede fünfte Analyse scheitert wie ein Groq-429 |

Mit Queue laufen Aufräumen, Medien-GC, Waisen-Check, Backfill,
Postgres-Backup und Stripe-Abgleich **im Leader** (nur ein
Prozess). Die Boot-Scans (`mark_stuck_as_error` …) und der stündliche
Waisen-Job-Sweep entfallen: der Leader nimmt Jobs ohne Task beim Start
selbst auf (Upload noch da → Analyse läuft erneut; sonst Fehler +
Erstattung; Render → zurück in den Editor).

### 11.2 Einschalten

1. Merge + Deploy wie immer. Railway-Log: `[db] applied schema
   migration(s) [5]` (einmal), sonst keine Änderung.
2. Einen ruhigen Moment wählen (Variablen-Änderung = Neustart; mit Queue
   ist das künftig egal, beim Umschalten selbst gilt noch WP1).
3. Railway → Backend-Service → Variables → `CLEO_TASK_QUEUE` = `1` →
   Deploy.
4. Im Log beim Start prüfen:
   - `[queue] task queue ON (CLEO_TASK_QUEUE=1): executors ingest=local render=local, running limits 2/40, queue cap 20` (2/4 ohne `CLEO_MODAL_RENDER_FN=render_r2`)
   - `[leader] leader:… leads (dispatcher, reaper, finalizer, maintenance); executors ingest=local render=local`
   - falls es beim Umschalten laufende Jobs gab:
     `[leader] took over: N job(s) without a task re-queued or settled`.
5. Kosten-Test (`synthetic:1`) laufen lassen: muss wie vorher `done`
   erreichen; `GET /admin/queue` (Header `X-Admin-Token`) zeigt Zähler,
   ältesten wartenden Task und Breaker.

### 11.3 Drei Tage beobachten (Ausstiegskriterium Phase P0)

Täglich im Railway-Log suchen:

| Suche | Erwartet | Wenn nicht |
|---|---|---|
| `[queue] ` (alle 5 min) | `oldest …` nie über ein paar Minuten, `running` ≤ Limit | hängt eine Kind fest: `GET /admin/queue`, dann 11.4 |
| `[reaper]` | selten, nur nach Deploys/Abstürzen, danach `→ queued` und der Job wird fertig | häufig → Worker hängen (Heartbeats fehlen): Log um die Zeit prüfen |
| `→ dead` / `given up` / `LEADERSHIP LOST` | keine | Job-ID notieren, `inspect_jobs` im Kosten-Test-Workflow |
| `[finalizer] … not settled yet` | keine (einzelne bei DB-Aussetzern ok) | wiederholt → DB-Problem; Tasks bleiben liegen, nichts geht verloren |
| `BREAKER OPEN`, `SPEND LIMIT`, `audio budget` | keine | OPERATIONS.md „Task-Warteschlange“ |
| `/admin/metrics` | Erfolgsraten wie vor dem Umschalten | Rückfall (11.4) |

Nach drei Tagen ohne hängende Tasks und mit grünen Metriken ist P0 durch.

### 11.4 Ausschalten / Rollback

- **Schalter:** `CLEO_TASK_QUEUE` löschen → Deploy. Der WP1-Weg läuft
  wieder. Beim Start markiert WP1 wie bisher alle Jobs in
  `pending`/`processing` als unterbrochen (`container_restart`, Minuten
  erstattet, Renders zurück in den Editor) — auch Jobs, die nur in der
  Warteschlange standen. Deren Tasks bleiben unbeachtet in der Tabelle
  liegen. Harmlos: schaltet man die Queue wieder ein, beendet ein Worker
  so einen Task sofort ohne Arbeit, weil sein Job nicht mehr läuft.
- **Code-Rollback** auf eine Version vor WP4: genauso (die neuen
  Tabellen stören alte Versionen nicht; die Migration bleibt).

### 11.5 Analysen auf Modal (Phase P1, `CLEO_EXECUTOR_INGEST=modal`)

**Wozu:** Heute läuft jede Analyse auf dem einen Railway-Container und
braucht dort `CLEO_DISK_FACTOR` (3,5) × die Upload-Größe an Platte —
große iPhone-Videos (1–4 GB) bekommen 507 `server_storage_full`, mehrere
gleichzeitig passen nicht. Mit dem Schalter läuft jede Analyse in einem
eigenen Modal-Container (8 Kerne, 16 GiB RAM, höchstens 2 h; bis
512 GiB Platte hat jeder von selbst, bestellt würde Modal sie wie
25,6 GiB RAM berechnen); Railway braucht dafür **keine Platte und kaum CPU**.

**Was wo läuft:**

| Schritt | Wo |
|---|---|
| Upload | Browser → R2 (wie bisher) |
| `POST /jobs`: Prüfung, Abbuchung, Task | Railway — Zulassung nur noch über Warteschlange/Limits, **keine Plattenprüfung** (auch nicht bei `/uploads/presign` und `/uploads/init`) |
| Längenprüfung (nur wenn `POST /jobs` die Länge nicht kannte) | gemessen auf Modal an der heruntergeladenen Kopie, **vor** der eigentlichen Analyse; entschieden (zu lang → abgelehnt, Abbuchung) auf Railway — der Container wartet so lange auf die Antwort |
| Download, Normalisieren (Mezz + Proxy), SmartCam, Lautheit/Peaks, **Groq-Transkription, Claude-Schritte**, Schnitt-Vorschau, Poster, CJK-Schriften, Filmstreifen | Modal `analyze_r2` (`backend/modal_analyze.py`) — dieselbe Funktion `pipeline.analyze_only` wie lokal |
| Speichern | Modal → R2, **dieselben Keys** `jobs/{id}/…` und dieselben Felder (`pipeline.store_analysis_outputs`, auch der lokale Weg speichert darüber) |
| Commit, Erstattung, True-up, Medien-GC, Events | Railway (Worker-Thread + Finalizer wie in P0) |

**Warum Groq und Claude mit auf Modal:** Transkription und LLM-Schritte
stecken mitten in der gemeinsamen Analyse (`src/plugin_api.analyze_video`
liest das ganze Video für Länge und Ton und ruft das LLM zwischen seinen
Durchgängen; Vorschau, Poster und Schriften brauchen das Transkript).
Sie auf Railway zu lassen hieße, Desktop-Code in `src/` zu ändern oder
`analyze_only` zu kopieren — und Railway bräuchte trotzdem die Mezzanine
auf der Platte. Deshalb bekommt Modal die beiden API-Keys über **ein**
neues Modal-Secret `cleocuts-ai`; die Keys auf Railway bleiben, wo sie
sind (Renders, Beiträge, Fallback). Fehler von Groq/Claude kommen
beschrieben zurück und werden auf Railway genau wie lokal eingeordnet
(Groq-Breaker, Anthropic-Ausgabenlimit, `no_speech`-Erstattung, …).

**Lease, Heartbeat, Fencing, Erstattung** bleiben wie in P0: ein
Worker-Thread auf Railway hält die Lease, solange Modal arbeitet, und
schreibt den Fortschritt (über ein `modal.Dict` `cleocuts-analyze`) in
den Job. Wird der Task weggenommen (Lease verloren, Neustart), wird der
Modal-Aufruf abgebrochen; ein Aufruf, den niemand mehr abbrechen konnte
(Railway neu gestartet), sieht am Dict, dass ein späterer Versuch
läuft, und speichert nichts mehr.

**Verwaiste Aufrufe:** Die Modal-Call-ID steht am Task
(`tasks.modal_call_id`). Wird ein Versuch ohne seinen wartenden Thread
beendet — Reaper (Neustart, Lease abgelaufen), Finalizer (Task
aufgegeben/fehlgeschlagen), Job gelöscht, beim Start ein neuer Leader für
alles, was nicht mehr geleast ist —, bricht Railway den Aufruf ab
(`FunctionCall.from_id(…).cancel()`) und setzt im Dict einen
Stopp-Zaun: der Container speichert danach nichts mehr. Auch der Aufruf
eines Exports wird so abgebrochen (einen Zaun hat er nicht). Das Präfix
`jobs/{id}/` einer auf Modal fehlgeschlagenen Analyse löscht der GC erst
nach Modals Funktions-Timeout + 5 min (wie bei Renders), damit ein
gerade laufender Upload nichts neu anlegt.

**Fehler:** Nimmt Modal den Aufruf nicht an (Ausgabenlimit, Kontingent,
gedrosselt, nicht erreichbar, nicht gestartet), **wartet** die Analyse,
bis Modal wieder annimmt. Das kostet keinen Versuch; nach mehreren
Absagen fragt immer nur noch ein Aufruf nach (Breaker `modal`), und der
nächste, wenn von ihm 3 min nichts zu hören ist. Dauert es länger als
`CLEO_PROVIDER_HOLD_S` (2 h): Fehler + Erstattung, auch wenn Modal wieder
annimmt, aber niemandem antwortet. Ein
abgestürzter, verdrängter oder stummer Container ist ein
Infrastruktur-Fehler: neuer Versuch (höchstens `CLEO_TASK_MAX_ATTEMPTS`,
3), danach Fehler + Erstattung
(`processing_interrupted`). **Modal-Timeout oder kein Ergebnis innerhalb
der Frist → sofort Fehler + Erstattung, kein neuer Versuch** (wie der
lokale Timeout: dasselbe Video liefe wieder hinein; im Task steht
`analyze_timeout`). Eine Längenmessung, die zu lange dauert, ist
ebenfalls unser Fehler (neuer Versuch), nie `unreadable_video`.

**Lokale Analysen im Modal-Modus:** Jobs, deren Upload noch als Datei auf
Railway liegt (von vor R2), analysiert Railway selbst — mit dem
**lokalen** Limit (`CLEO_MAX_ANALYZE`, 2) und der Plattenprüfung, nicht
mit dem Modal-Limit. Ebenso, wenn `analyze_r2` **nicht deployt** ist
(`NotFoundError`): der Versuch geht ohne Anrechnung zurück in die
Warteschlange, Railway analysiert für die nächsten 10 min lokal und
schaut dann wieder nach (ERROR-Log `analyze_r2 IS NOT DEPLOYED`). Das
ist die sicherere Wahl als ein Start-Abbruch: kein Job scheitert daran,
und mehr als 2 Analysen laufen auf Railway nie gleichzeitig.

**Einschalten** (Voraussetzung: 11.2 läuft, `CLEO_TASK_QUEUE=1`;
`CLEO_MEDIA_BACKEND=r2` und das Modal-Secret `cleocuts-r2` gibt es schon,
10.2):

1. **Modal-Secret `cleocuts-ai` anlegen** (einmalig, das ist das einzige
   neue Secret): Modal → Secrets → Create → Custom, Name `cleocuts-ai`,
   zwei Einträge mit **denselben Werten wie auf Railway**:
   `GROQ_API_KEY`, `ANTHROPIC_API_KEY`. (Oder auf einem Rechner mit
   Modal-Login: `modal secret create cleocuts-ai GROQ_API_KEY=… ANTHROPIC_API_KEY=…`
   — nicht in ein geteiltes Terminal-Log.) Wer einen Key auf Railway
   wechselt, wechselt ihn hier mit.
2. **GitHub → Actions → "Deploy Modal render" → Run workflow.** Im Log:
   `Modal secret cleocuts-ai found — deploying analyze_r2 too.` (Ohne das
   Secret: `analyze_r2 not deployed …` — dann nicht weitermachen.)
   Danach deployt jeder Push auf `main` analyze_r2 automatisch mit.
3. **Kosten-Test vorher** (optional, empfohlen): erst Schritt 4 in einem
   ruhigen Moment, dann sofort GitHub → Actions → "Cost test" mit
   `runs` = `synthetic:1`, `ingest_executor` = `modal`; der Lauf bricht
   vor dem Upload ab, wenn der Server nicht auf Modal analysiert, und
   druckt die Analyse-Zeit. Danach `iphone4kloop:10` (≈ 2 GB 4K-HEVC,
   10 min) — genau der Fall, der heute mit 507 abgelehnt wird.
4. **Railway → Backend-Service → Variables:** `CLEO_EXECUTOR_INGEST` =
   `modal` → Deploy. Im Log beim Start:
   `[queue] task queue ON (CLEO_TASK_QUEUE=1): executors ingest=modal render=local, running limits 40/40, queue cap 500`.
   Pro Analyse: `[modal] analyze_r2 for job … spawned, deadline … s`.
   `GET /admin/queue` zeigt `"executor": "modal"`, `limit` 40,
   `max_queue` 500.
5. Optional `CLEO_MAX_RUNNING_INGEST` (40) und `CLEO_MAX_QUEUE` (500)
   anpassen. Schreibt Groq das Gesprochene auf (11.6), ist meist Groq die
   echte Obergrenze: das Audio-Budget `CLEO_GROQ_ASH_BUDGET` (11.1) lässt
   Analysen sonst warten.
6. **40 zugleich ausprobieren** (einmal, in einem ruhigen Moment; kostet
   etwa 1 bis 4 USD, vorher auf modal.com/settings/usage nachsehen, ob so viel
   frei ist): GitHub → Actions → „Load test (WP7)“ → Run workflow mit
   `scenario` = `burst`, `args` =
   `--executor modal --clips synthetic:2x60 --window 20 --render --max-usd 6`,
   Kosten-Häkchen an. Im Log steht `ingest executor modal, 40 parallel + 500
   queued`. Etwa eine Minute nach `uploading 60 clips` „Ops inspect“ starten:
   unter „task queue now“ steht `ingest (modal): queued 20 …, running 40/40`
   (ungefähr), kein Breaker ist offen. Am Ende ist der Lasttest grün: 60
   angenommen, 60 fertig, keins doppelt, die Schlange so schnell wie
   vorhergesagt. `/status` nennt danach weder `ears_failed` noch
   `breaker_open`. Der Lauf löscht seine Videos selbst. Klemmt etwas:
   `CLEO_MAX_RUNNING_INGEST=20` auf Railway, dann ist es wie vorher.

**Ausschalten:** Railway → `CLEO_EXECUTOR_INGEST` löschen → Deploy.
Neue Analysen laufen wieder auf Railway (mit Plattenprüfung, Limits 2/20
wie vorher). Analysen, die beim Umschalten auf Modal liefen, werden beim
Neustart wie jede unterbrochene Analyse erneut eingereiht (11.1: Reaper)
und laufen dann lokal. analyze_r2 und das Secret dürfen deployt bleiben
— ohne die Variable ruft sie niemand. (Ganz zurück: das Secret
`cleocuts-ai` löschen, dann deployt "Deploy Modal render" analyze_r2
nicht mehr.)

**Weitere Variablen** (nur bei Bedarf):

| Variable | Default | Wirkung |
|---|---|---|
| `CLEO_MODAL_ANALYZE_DEADLINE_S_BASE` / `_PER_S` / `_PER_GB` / `_MAX` | 900 / 3 / 120 / 7500 | Wartezeit auf einen Modal-Aufruf: 900 s + 3 × Videolänge + 120 s pro GB Upload, höchstens 2 h 5 min (Modals eigene Grenze für analyze_r2: 2 h); danach Abbruch, Fehler + Erstattung |
| `CLEO_MODAL_POLL_S`, `CLEO_MODAL_START_TIMEOUT_S` | 10, 120 | wie beim Render (9.3); nicht gestartet nach 120 s und kein Container → nicht angenommen, die Analyse wartet (oben „Fehler“) |
| `CLEO_MODAL_LIFE_START_S` | 420 | kein Lebenszeichen (kein Fortschritt, kein Herzschlag) so lange nach dem Start des Aufrufs → Versuch abgebrochen (`analyze_unavailable`), neuer Versuch auf frischem Container (0 = aus) |
| `CLEO_MODAL_LIFE_SILENCE_S` | 180 | der Herzschlag des Containers (alle 20 s, `modal_analyze.ALIVE_EVERY_S`) bleibt so lange aus → Versuch abgebrochen (`analyze_stalled`), neuer Versuch (0 = aus). Vorher wartete ein hängender Aufruf die ganze Frist ab (~18 min bei 1 min Video) und scheiterte ohne zweiten Versuch. Beide Regeln gelten nur, solange der Kanal (Modal Dict `cleocuts-analyze`) antwortet: ist er weg oder nicht lesbar, gilt wie früher nur die Frist |
| `CLEO_MODAL_STUCK_S` | Hälfte der Frist, mind. 900 | der Container lebt (Herzschlag kommt), aber die Analyse selbst meldet so lange keinen Fortschritt und prüft keinen Abbruch („idle“ im Herzschlag) → hängt, Versuch abgebrochen (`analyze_stalled`), neuer Versuch (0 = aus) |

Nicht-geheime Analyse-Schalter von Railway (`CLEO_DISFLUENT_PROMPT`,
`CLEO_SUSTAINED_VOWEL_CUTS`, `CLEO_GROQ_MAX_RETRY_WAIT`,
`CLEO_GROQ_DEBUG`, `CLEO_CAPTION_PRESETS_LIVE`, `CLEO_EARS`) schickt das
Backend bei jedem Aufruf mit; Keys nie.

**Kosten** (Modal $0,0000131 pro Kern-s und $0,00000222 pro GiB-s →
8 Kerne + 16 GiB ≈ **$0,00014/s ≈ $0,50 pro Container-Stunde**, nur
solange er läuft; Leerlauf nach 10 s beendet): geschätzt 15–25 s
Container-Zeit pro Videominute bei 1080p, 40–60 s bei 4K-HEVC-HDR →
**≈ $0,002–0,004 bzw. $0,006–0,009 pro analysierter Minute**. Dafür
entfallen auf Railway die Analyse-CPU (≈ $0,002/min nach
`CLEO_COST_RATES`) und der Egress beim Hochladen der Ergebnisse nach R2
(≈ $0,015/min, 10.9). Groq (≈ $0,0019/min) und Claude
bleiben gleich. Die echten Zahlen: `GET /admin/costs` (`usd_modal`,
`modal_s`, `wall_s_analyze` je Job) bzw. die Tabelle des Kosten-Tests.

**Daten, die Modal verlassen** (seit 1. Oktober 2026): Was ein Container
nach R2 schreibt, kostet $0,04 pro GiB; das erste TiB im Monat ist frei,
Modals eigenes Volume zählt nicht. Ein 10-Minuten-Handyvideo schickt etwa
2,3 GB (Arbeitskopie 1,3, fertiges Video 0,8), also **$0,086**: so viel
wie alles andere an ihm zusammen. `GET /admin/costs` nennt es
`usd_egress` und rechnet, als wäre das freie TiB schon verbraucht;
`usd_egress_est` ist die Schätzung für Railway.

### 11.6 Eigene Spracherkennung (`CLEO_EARS`)

Dasselbe Modell wie bei Groq (Whisper large-v3), aber auf einer eigenen
Grafikkarte bei Modal: die App `cleocuts-ears` (`backend/modal_ears.py`).
Sie läuft nur, während sie etwas aufschreibt, und kurz danach. Einen
neuen Schlüssel oder ein neues Secret braucht sie nicht.

| `CLEO_EARS` | Analysen und zurückgeholte Stellen im Editor |
|---|---|
| nicht gesetzt | wie `own`, wo die Analysen auf Modal laufen (`CLEO_EXECUTOR_INGEST=modal`, also live), sonst wie `groq` |
| `groq` | schreibt Groq auf |
| `own` | schreiben wir selbst auf. Klappt das nicht, springt Groq ein: wenn unsere App einen Fehler hat, zu spät antwortet oder Modal keine Grafikkarte frei hat (Analyse: 2,5 Minuten Wartezeit, eine Stelle im Editor: 1 Minute). Kann Groq auch nicht, wartet die Analyse wie bei jedem Ausfall (`breaker_open`, bis zu 2 h) |

Schreiben wir selbst auf, gelten Groqs Grenzen nicht: kein
Stundenbudget, kein Anteil vom Tag, und `groq_low` warnt nur, wenn Groq
gerade einspringt. Lehnt Groq den Schlüssel ab, warnt `groq_key` weiterhin: Dann
fehlt die Reserve. Der Schlüssel `GROQ_API_KEY` bleibt trotzdem, wo er
ist (Railway und Modal-Secret `cleocuts-ai`), sonst gibt es keine
Reserve.

**Prüfen,** vor jeder Änderung daran:

1. GitHub → Actions → „Deploy Modal render“ (läuft nach jedem Merge von
   selbst). Der letzte Schritt, „Deploy the speech recognition“, muss grün
   sein. Beim ersten Mal dauert er etwa zehn Minuten. Ist er rot, laufen
   Analysen und Exporte trotzdem: Ihr Teil ist dann schon erneuert.
2. Actions → **Compare AI models**, `steps`: `ears --service`.
   Zeigt für dieselben Aufnahmen eine Zeile für Groq und eine für unsere:
   falsche Wörter (`wrong %`), gefundene Befehle (`commands`), Wörter in
   der Stille (`in silence`), Abstand der Wortzeiten (`begin`, `end`).
   Kostet ein paar Cent und etwa zehn von Groqs Anfragen.
3. Ein ganzes Video, ohne für andere etwas zu ändern: Actions → **Cost
   test**, `runs` = `phone1080:2`, `ears` = `own`. In der Tabelle steht
   unter „Teile“ dann `ears` und kein `groq`. Steht dort beides, ist Groq
   eingesprungen.
4. **Ops inspect** zeigt, wer gerade aufschreibt: „speech recognition: our
   own“.

**Zurück zu Groq:** Railway → Backend-Service → Variables: `CLEO_EARS` =
`groq` → Deploy. Sofort schreibt wieder Groq auf (höchstens 100 Anfragen
am Tag). Fertige Projekte ändern sich nie.

**Grenzen:** höchstens 8 Grafikkarten für Analysen und 2 für den Editor,
zusammen die 10, die unser Tarif bei Modal erlaubt. Eine schreibt etwa 45
Minuten Ton in einer Minute auf. Im Editor gehen höchstens 8 Stellen
gleichzeitig; ist alles belegt, versucht es der Editor von selbst noch
einmal. Die erste Stelle dauert etwa 7 Sekunden (die Grafikkarte startet),
jede weitere 3.

**Kosten:** 0,03 bis 0,035 Cent je Sekunde. Ein Video von 10 Minuten
braucht 12 Sekunden, dazu etwa 10 zum Starten und 15 Leerlauf, wenn
gerade kein anderes kommt: 0,5 bis 1,3 Cent (Groq: 1,9 Cent). Jeder
Aufruf bucht Start und Leerlauf mit (`usd_ears`, `ears_s`), die
Tagesgrenze der Ausgaben zählt sie also mit. Mehr als rund 12 Dollar in
der Stunde kann es nie werden: So viel kosten alle 10 Grafikkarten ohne
Pause. Eine, die hängt, wird abgeschaltet, wenn Groq einspringt.

**Modell oder Pakete ändern:** Modell mit Prüfsummen oben in
`backend/modal_ears.py`; die Bibliotheken der Grafikkarte stehen in
`backend/requirements-gpu.txt` (`scripts/lock-packages.sh`). Danach
Schritt 2, bevor es zusammengeführt wird.

## 12. Untertitel v2 im Export (UT4)

Der Export zeichnet die Untertitel mit derselben Engine wie die Vorschau
im Editor (`web/src/lib/captions`, auf dem Render-Server per Node), in
**einem** ffmpeg-Durchgang statt Brennen pro Clip + Zusammenfügen.
Code: `backend/captions_v2.py`, `backend/captions/` (Node-Paket + Build),
`web/src/lib/captions/node/`.

| Variable (Railway) | Default | Anders | Zurück |
|---|---|---|---|
| `CLEO_CAPTION_ENGINE` | nicht gesetzt = `v2`: der **erste** Export jedes Projekts mit Edit-Dokument (UT3) läuft mit v2, wenn sein Stil in `CLEO_CAPTION_PRESETS_LIVE` steht und die Sprache kann | `optin`: alle bekommen v1, nur ein Browser, der einmal mit `?captions=v2` geöffnet wurde, bekommt v2 (unten) | `v1` oder `off`: niemand bekommt v2, auch nicht per `?captions=v2` |
| `CLEO_LOUDNORM` | aus: Lautstärke wie aufgenommen | `1`: v2-Exporte auf −14 LUFS (Messung aus der Analyse) | Variable löschen |
| `CLEO_EXPORT_MAX_MBIT` | 10: höchstens so viele Mbit/s Bild bei 1080p30; ein Video, das damit über 130 MB käme, bekommt weniger (bis 4,5: rund 4 Minuten passen), sonst stürzt Safari beim Sichern in „Fotos“ ab | andere Zahl; `0`: ohne Grenze (4 Minuten bis 600 MB). Auch auf Modal nötig, dort rechnet der Export | Variable löschen |

- **Ein Projekt behält seine Technik:** Beim ersten Export wird `v1`
  oder `v2` am Job gespeichert (`caption_engine`) und nie mehr geändert.
  Umschalten wirkt also nur auf Projekte, die noch nie exportiert wurden.
- **Voraussetzung:** Modal ist neu deployt (GitHub-Action "Deploy Modal
  render" läuft bei jedem Push auf main von selbst; das Image baut
  dann Node 22 und den Untertitel-Layer, der erste Build dauert einige
  Minuten länger) **und** `CLEO_MODAL_RENDER_FN=render_r2`. Auf dem
  alten Volume-Weg (`render_burn_concat`) und beim lokalen Notfall-Render
  ohne Node wird auch ein v2-Projekt mit v1 exportiert (Log-Zeile
  `[captions] … rendering v1 captions`).
- **Nur für dich testen (`CLEO_CAPTION_ENGINE=optin`):** dann bleiben
  alle Kunden bei v1. Öffne einmal `cleocuts.com/app?captions=v2` —
  dein Browser merkt sich das, im Export-Bereich des Editors steht dann
  klein „Neue Untertitel (Test)“. Jeder **erste** Export eines Projekts
  aus diesem Browser fragt v2 an (sonst gelten dieselben Regeln:
  Edit-Dokument, Stil live, Sprache passt; danach bleibt das Projekt
  dabei). `?captions=v1` schaltet deinen Browser zurück. Mit `v1`/`off`
  wird die Anfrage ignoriert, mit dem Default `v2` ist sie unnötig
  (`?captions=` ändert dann nichts).
- **Notbremse:** `CLEO_CAPTION_ENGINE=off` (wirkt nur auf Projekte, die
  noch nie exportiert wurden). Prüfen, ob ein Export v2 bekam: Log
  `[captions] v2 primary: … frames`.
- **Stile:** Ohne `CLEO_CAPTION_PRESETS_LIVE` sind alle 37 Stile live
  (die 12 aus UT5 und 25 aus dem Katalog v2, Wellen 1, 2 und 3a; jeder
  steht in der Paritätsprüfung Vorschau ↔ Export). Ein Stil, den du im
  Abnahmeblatt **nicht** abhakst, fliegt raus, indem du die Liste setzt,
  z. B. `CLEO_CAPTION_PRESETS_LIVE=power,clipper,karaoke` — der Stil-Tab
  bietet dann nur diese an. Ist die Liste gesetzt, kommen neue Stile erst
  dazu, wenn ihre Ids drinstehen.
- **Neue Stile deployen** (z. B. Welle 3a: `lightbold`, `serifmix`,
  `magazine`, `script`, `notes`, `retro`, `typewriter`, `pixel`,
  `terminal`): erst API und Modal-Render-Image (mit neu gebautem
  `backend/captions/render_layer.mjs`), dann das Web. Eine alte API lehnt
  „aa“ (Kleinbuchstaben, `case: "lower"`) mit 400 ab; ein alter Render
  kennt die neuen Stile nicht und zeichnet Power.
- **Welle 3b, Dokument-Version 3:** neue Projekte bekommen ein
  Edit-Dokument `v: 3` (neue Regeln für die zwölf ersten Stile, z. B. eine
  Markierungsfarbe für Minimal, Untertitel-Balken und Elegant); ein
  bestehendes Projekt behält seine Version beim Bearbeiten und sieht aus
  wie vorher. **Migration:** noch nie exportierte Projekte mit Karaoke,
  Wort für Wort, Neon, Sunset, 3D, Textmarker, Metall oder Mega auf
  Vietnamesisch oder mit Mega auf Rumänisch wechseln im Editor und im
  Export auf v1-Untertitel (Log `script_unsupported:<stil>/<sprache>`):
  die Schrift dieser Stile hat nicht alle Buchstaben der Sprache. Vorher
  bekamen sie v2, und ihr Export scheiterte an den fehlenden Buchstaben.
  Auf v2 gepinnte Projekte bleiben bei v2.
- **Editor (UT5):** Mit v2 (Default; bei `optin` nur in deinem `?captions=v2`-Browser) zeigt
  der neue Editor die Untertitel so, wie der Export sie zeichnet: Stil
  wählen im Tab „Stil“, einen Untertitel in der Vorschau ziehen
  (Position) oder an der Ecke ziehen (Größe), dann „Nur hier“ oder
  „Überall“. Ohne v2 bleibt der Editor wie bisher.
- **Emoji:** Emoji und Symbole, die keine Untertitel-Schrift hat, lässt
  die Engine weg — in der Vorschau und im Export gleich, der Export
  scheitert nie daran (Log: `[captions] warning: N emoji/symbol
  character(s) … left out`, nur die Anzahl). Eine Farb-Emoji-Schrift im
  Render-Image (Noto Color Emoji, 10,8 MB; @napi-rs/canvas könnte sie
  zeichnen) ist bewusst nicht drin: die Vorschau bräuchte dieselbe
  Schrift (10,8 MB im Browser), sonst sähen Emoji und Zeilenumbrüche
  anders aus als im Export.
- **Japanisch/Koreanisch/Chinesisch:** Fehlt der Teil-Schriftsatz des
  Projekts ein Zeichen (z. B. nach einer Korrektur), wird er vor dem
  Export neu erzeugt. Klappt das nicht, läuft ein noch nie exportiertes
  Projekt mit v1; ein v2-Projekt bekommt „Render failed“ (nie Kästchen
  statt Zeichen).

## 13. Nochmal bearbeiten, Export-Grenze, Sofort-Export (UX11)

Ein fertiges Video lässt sich wieder öffnen und neu exportieren; der
Export im neuen Editor bleibt im Editor (Export-Blatt → Fertig-Ansicht).
**Die Oberfläche (Export-Blatt, neue Fertig-Ansicht, „Nochmal
bearbeiten“) gehört zum Editor v2** (`NEXT_PUBLIC_EDITOR_V2`, Default
an, §3.2): Wer den alten Editor hat (`?editor=v1`, `optin`, `off`), behält den Export-Ablauf und die alte
Fertig-Ansicht unverändert. **Auch serverseitig gilt jede UX11-Regel
nur für Exporte aus dem v2-Export-Blatt** (`POST /render` mit
`"client": "v2"`, am Job als `export_client` vermerkt): Sofort-Export,
Bonus-Clips nur bei unveränderter Timeline, Post-Text behalten. Ein
v1-Export (ohne Marker) verhält sich wie vor UX11 (Post-Text bei jedem
Export neu, Dateiname `cleo_{id}_{format}.mp4`) — nur die Export-Grenze
(`CLEO_EXPORTS_PER_VIDEO`) und die Schutzgrenzen
(`CLEO_MAX_RENDERS_PER_JOB_DAY`, `CLEO_MAX_RENDERS_PER_USER`,
`CLEO_MAX_RENDER_QUEUE`) gelten für jeden Export, auch ohne Marker (sonst
könnte ein Skript sie mit einer Anfrage ohne Marker umgehen). Aus
demselben Grund gelten **mit Konten** auch die zwei Regeln, die einen
KI-Aufruf sparen, für jeden Export: Bonus-Clips nur bei unveränderter
Timeline, Post-Text behalten.
Neue Dateinamen nur mit `GET /jobs/{id}/download?name=v2` (die
v2-Fertig-Ansicht, die Vorschau und das ⋯-Menü).
`/download` antwortet mit `Cache-Control: no-store`, auch seine 307 nach R2: derselbe Link meint nach einem neuen Export die
neue Datei. Die Web-App hängt außerdem die Export-Generation an (`v=`,
`renders_ok`, wie bei `/watch`), der Server ignoriert sie.
`?as=url` antwortet statt der Datei mit `{"url", "name"}` (für
„Video sichern“, siehe CORS in 10.2).
Mit Konten tragen die Adressen eines fertigen Videos das `download_token`
ihres Projekts (`?t=`; es steht in `GET /jobs/{id}`, `GET /jobs` und
`GET /jobs/status`): die im Player (`/watch`) und die der Downloads. Es
öffnet das fertige Video, die Clips und die Untertitel-Dateien dieses
Projekts, sonst nichts, am Tag der Ausgabe und am Tag danach (UTC).
`GET /jobs/{id}` nennt es für den Player noch einmal als `watch_token`:
Fehlt das, ist der Server älter als die Website (beim Deployen ein paar
Minuten lang), und der Player nimmt wie früher das `media_token`. Der
Editor und die Bilder nehmen immer das `media_token` des Kontos aus
`GET /me`. Adressen von vorher, die es noch tragen, gehen, bis es abläuft.
Code: `backend/exports.py` (Regeln), `backend/main.py` (`POST
/jobs/{id}/reopen`, `POST /jobs/{id}/render`, `_run_spec`),
`web/src/features/editor/export/`, `web/src/features/project/DoneView.tsx`.

**Fertigstellen aus der Vorschau (PR2):** `/app/p/{id}` exportiert ohne
Editor: `POST /jobs/{id}/render` mit `{"client": "v2", "source":
"stored", "disabled_cuts": []}` (bei Opt-in plus `"caption_engine":
"v2"`) und ohne `subtitles`. Der Server nimmt die gespeicherte
Bearbeitung, gelesen im selben Schritt, der den Export startet (eine
Speicherung aus einem anderen Tab kurz davor ist also dabei): die Wörter
des Edit-Docs ohne die geschnittenen Bereiche (`exports.stored_units`),
keine Untertitel, wenn alle Wörter gelöscht sind, ohne Doc die
Untertitel der Analyse. Ein Wort gilt als geschnitten wie im Editor und
in der Vorschau: ein Wort über 1,2 s (Whisper zieht Wörter über eine
Pause) bleibt, solange sein Anfang oder sein Ende zu hören ist
(`testdata/cut_words_vectors.json` prüft Server und Web gegeneinander).
Ein Job ohne Doc mit Textänderungen, die nur als Sätze gespeichert sind
(`/phrases`), bekommt 422 `needs_editor`: nichts startet, die Vorschau
schickt in den Feinschliff (dessen Export nimmt die Sätze mit). Sonst gilt
alles wie beim Export-Blatt (Export-Grenze, Schutzgrenzen, Sofort-Export).
Nicht dabei, weil nur ein offener Editor sie
setzt: der Untertitel-Umbruch an der Sprungstelle einer umsortierten
Timeline und Satz-Änderungen aus dem v1-Editor, die neuer sind als das
Doc. Ein Server vor PR2 antwortet 400; die Vorschau zeigt den Fehler.
`GET /jobs/{id}` hat dazu `no_cuts` und `captions_off` (die Schritte,
die die Vorschau beim Bearbeiten auslässt). Bei `captions_off` („Ohne
Untertitel“) ohne eigenes v1-`caption_preset` rendern Exporte mit
`"client": "v2"` (Vorschau, Export-Blatt des Editors) und der Vorab-Render
mit `caption_preset` `none`: so brennt auch der v1-Weg keine Untertitel
ein (vorher sein Standard „clean“); am Job selbst ändert sich nichts.

| Variable (Railway) | Default | Wirkung |
|---|---|---|
| `CLEO_EXPORTS_PER_VIDEO` | `3` | so oft lässt sich ein Video exportieren, danach 409 `export_limit` (unten). Nur `0` schaltet die Grenze aus; ein Wert, der keine solche Zahl ist, zählt als 3 |
| `CLEO_MAX_RENDERS_PER_USER` | `1` | gleichzeitige Exporte pro Konto (mit Konten); mehr → 429 `too_many_renders` („Bitte warte …“). `0` = aus |
| `CLEO_MAX_RENDERS_PER_JOB_DAY` | `20` | gestartete Exporte pro Video in 24 h → 429 `render_limit` (mit `resets_at`: ab wann es wieder geht). Wo die Export-Grenze greift, sind es Grenze + 5 (also 8; das erreichen nur Exporte, die scheitern), ein niedrigerer Wert der Variable gilt auch dort. `0` = aus |
| `CLEO_MAX_RENDER_QUEUE` | `200` | wartende Exporte, darüber 503 `server_busy` + Retry-After (ohne Task-Warteschlange, Abschnitt 11: `50`). `0` = aus |
| `CLEO_SPECULATIVE_RENDER` | aus | `1`: Sofort-Export (unten) |
| `CLEO_SPEC_WORKERS` | `1` | gleichzeitige Vorab-Renders (eigener Pool, nie ein Kunden-Slot) |

**Nochmal bearbeiten** (`POST /jobs/{id}/reopen`): fertig → „Bereit zum
Bearbeiten“. Der bisherige Export (Video, Vorschaubild, Bonus-Clips,
Post-Text, SRT/VTT) bleibt herunterladbar, bis ein neuer Export fertig
ist; scheitert der neue, bleibt der alte. Antworten: 409 `busy` (läuft
gerade), 409 `media_unavailable` (Original weg), 410 `media_expired`
(Aufbewahrung abgelaufen), 409 `not_editable` (Analyse war
fehlgeschlagen), 409 `export_limit` (alle Exporte verbraucht: niemand
bearbeitet umsonst). Das Wiederöffnen startet die Aufbewahrungsfrist neu
(`expires_at` folgt `updated_at`) — gehört in die FAQ. Mit der
Speicherregel (Abschnitt 14) nicht mehr: dort zählen Upload und letzter
Export.

**Untertitel-Technik bei Nochmal bearbeiten (UT4-Pinning):** ein Projekt
behält die Technik seines **ersten** Exports bei jedem weiteren Export.
- Vor UT4 exportierte Projekte (kein `caption_engine`, aber Ausgaben
  vorhanden) exportieren wieder mit v1 und werden dabei auf v1 gepinnt
  (`exported_before`) — sie sehen nach dem Neu-Export aus wie vorher.
- Ein auf v1 gepinntes Projekt im neuen Editor: der
  Stil-Tab ändert seinen Export nicht; der Editor sagt das im
  Hinweis „Seine Untertitel behalten den Look des ersten Exports“.
- Ein auf v2 gepinntes Projekt exportiert immer v2 — auch wenn
  `CLEO_CAPTION_ENGINE` später auf `v1`/`off` gestellt wird (das wirkt
  nur auf nie exportierte Projekte); scheitert dann der v2-Aufbau, gibt
  es „Export fehlgeschlagen“ statt eines anderen Looks.
- Der Vorab-Render (Sofort-Export) ist der erste Render eines Projekts
  und pinnt v2; scheitert er, wird das Pinning zurückgenommen.

**Drei Exporte pro Video (Owner-Entscheidung, 22. Dezember 2026):** ein
Video lässt sich `CLEO_EXPORTS_PER_VIDEO` (3) Mal exportieren, danach
nicht mehr — egal wie viele Minuten übrig sind, und dazukaufen kann man
keinen. Exporte kosten nie Minuten. Wer das Video dann noch anders will,
lädt es neu hoch.
- **Was zählt:** jeder Export, der mit einem fertigen Video endete, auch
  der Sofort-Export (am Job: `renders_ok`, plus einer, wenn der
  Vorab-Render genommen wurde). Gescheiterte, abgebrochene und
  unterbrochene zählen nicht. Bei einem Projekt aus der Zeit ohne Konten
  zählen die Exporte von damals mit.
- **Für wen:** jedes Konto, dessen Uploads Minuten kosten (Gate nicht
  `off`, oder Billing an), nicht für dich (Owner) und den Service-Nutzer.
  Ohne Konten gibt es keine Grenze.
- **Wann abgewiesen wird:** wo auch Uploads abgewiesen werden — Gate `on`
  oder `CLEO_BILLING_ENFORCE=1` — mit 409 `export_limit` (`limit`), bevor
  etwas startet: beim Export und schon beim Wiederöffnen. Ein Projekt, das
  noch offen ist, lässt sich weiter bearbeiten und speichern. Im
  Schattenbetrieb und bei Billing ohne Durchsetzung laufen die Exporte;
  der Schatten zählt sie im Dashboard.
- **Was die Web-App sieht:** `exports_limit` und `exports_left` in
  `GET /jobs/{id}` und den Antworten von `render` und `reopen` (beide
  `null`, wo keine Grenze gilt), `exports_per_video` in `GET /config`
  (`null` ohne Konten). Die App zeigt diese Zahlen; die
  Nutzungsbedingungen der Beta (§ 8) nennen sie selbst: wer
  `CLEO_EXPORTS_PER_VIDEO` oder `CLEO_MIN_CHARGE_SECONDS` ändert, ändert
  auch `VIDEO_RULES` in `web/src/lib/legal.ts`.
- **Ein gescheiterter Export zählt nicht,** darum soll keiner absichtlich
  scheitern können: mit Konten lehnt der Server vorher ab, was nie ein
  Video würde (400: Untertitel ohne brauchbare Zeiten, `disabled_cuts`,
  die es nicht gibt, eine leere Timeline). Ein Ergebnis, das sich nicht
  speichern lässt, wird nicht nochmal gerendert, und was ein gescheiterter
  Export an KI-Kosten hatte, wird gebucht.
- **Länge:** wo die Export-Grenze gilt, ist ein fertiges Video höchstens
  doppelt so lang wie der Upload plus 1 Minute, sonst 400
  `timeline_too_long` (ein auf ein Viertel verlangsamter Clip zählt
  vierfach) — auch mit `CLEO_EXPORTS_PER_VIDEO=0`. Und höchstens so lang,
  wie ein Render in Modals 60 Minuten schafft: gut 66 Minuten
  (`pipeline.longest_render_s`), sonst bräche er ab, zählte nicht und
  liefe wieder an. Ein Upload, den der Server angenommen hat, lässt sich
  immer ganz exportieren (plus 1 Minute).
- **Neustart während eines Exports** (ohne Warteschlange, mit Konten): hat
  noch vor weniger als 10 Minuten etwas an dem Export geschrieben, lässt
  der neue Prozess ihn in Ruhe — der alte rendert ihn bei einem Deploy
  vielleicht noch zu Ende. Alle 5 Minuten prüft er nach. Andere Videos des
  Kontos lassen sich solange exportieren. Ein Video, das
  erst fertig wird, wenn das Projekt schon wieder offen ist, wird
  verworfen und zählt nicht.

**Qualität:** 720p oder 1080p, höchstens die des Originals. 4K gibt es
nicht: `POST /jobs` analysiert immer in 1080p (eine höhere `resolution`
wird dazu), und eine alte Seite, die noch einen 4K-Export anfragt, bekommt
1080p.

**Breite Pixel:** manche Kameras speichern ein Bild schmaler, als es
gezeigt wird (HDV und AVCHD mit 1440 × 1080, DV, ein Handy mit
anamorphem Objektiv). Die Analyse macht daraus ein normales Bild, so
breit, wie jeder Player es zeigt; Editor, Zuschnitte, Untertitel und alle
Exporte stimmen dann. Ein Film, der dadurch breiter ist als 16:9 (etwa
1920 × 810), behält 1080p in der Auswahl. Bei Projekten, die vorher
analysiert wurden, macht das der Render beim Export: dafür braucht auch
Modal die neue Version.

**Sofort-Export** (`CLEO_SPECULATIVE_RENDER=1`): direkt nach der Analyse
rendert der Server ein Projekt, dessen erster Export v2 wäre (also mit
`CLEO_CAPTION_ENGINE` nicht gesetzt oder `v2`), einmal vorab — auf einem eigenen kleinen Pool,
nie über einen Kunden-Slot, und nicht, wenn mehr als die Hälfte von
`CLEO_MAX_RENDER_QUEUE` wartet. Exportiert der Nutzer ohne Änderung
(gleiche Schnitte, gleicher Stil, gleicher Text — auch keine noch nicht
gespeicherte Änderung), ist die Fertig-Ansicht sofort da; er zählt als
einer der Exporte des Videos. **Vor dem Einschalten zu tun:** die
Projektliste rechnet die übrigen Exporte aus `renders_ok`, und darin fehlt
der Sofort-Export (`exports.exports_done` zählt ihn mit). Eine Zeile sagt
sonst noch „Bearbeiten bis …“, obwohl kein Export mehr übrig ist; die
Vorschau und der Server zählen richtig. Abhilfe: `exports_done` in die
Zeilen von `GET /jobs?fields=summary` und `GET /jobs/status` aufnehmen und
in `web/src/features/jobs/ProjectRow.tsx` benutzen.
Jede Änderung macht den Vorab-Render ungültig; seine Dateien werden beim
nächsten Export gelöscht. Sinnvoll nur mit `render_r2` auf Modal (sonst
rendert der API-Server selbst). Ein Vorab-Render, den ein Neustart
abgeschnitten hat (bleibt „running“), wird beim Start (ohne
Warteschlange sofort, mit Warteschlange nach Modal-Timeout + 5 min) und
stündlich als gescheitert abgeschlossen: Pinning zurück, `r{gen}/` zum
Löschen vorgemerkt (Log `[spec] settled …`). Notbremse: Variable löschen.

**Fertig-Ansicht:** drei Schritte. 1 Speichern: Download (Dateiname
`{titel}_cleocuts_9x16.mp4`, auch bei japanischen/russischen Titeln), am
iPhone „In Fotos sichern“ über das Teilen-Menü (bis 140 MB; darüber ein
Download in „Dateien“, mit einer Anleitung zu „Fotos“), auf Android „Speichern oder teilen“ bis 50 MiB.
2 Post-Text bearbeiten/kopieren (beim Export aus dem bearbeiteten Text erzeugt; ein
v2-Neu-Export mit gleichem Text und Schnitt behält ihn, kein „Neu
erzeugen“). 3 Posten: öffnet TikTok, Instagram, YouTube, WhatsApp (am
Handy die App). SRT/VTT gibt es nur noch über
`GET /jobs/{id}/captions.srt|vtt`. Darunter Bonus-Clips, nur
bei unveränderter Timeline und ≥ 90 s, „Cleo cut“-Tipp, Umfrage
„Musstest du woanders schneiden?“ ab dem 2. fertigen Export, den ein Tab
zeigt (Fertig-Ansicht des Editors oder Vorschau eines fertigen Projekts,
auch eines älteren; jeder Export eines Projekts zählt einmal), dann bei
jedem weiteren, bis sie in diesem Tab beantwortet ist. Gezählt nur im
Seitenspeicher, nichts auf dem Gerät: Neuladen oder ein neuer Tab zählt
von vorn, keine Wochenpause. `POST /feedback` → Job-Event
`feedback_post_export` (90 Tage, auch nach dem Löschen des Projekts).

**Noch nicht drin (eigene Pakete):** Testimonial-Anfrage nach dem 3.
Export (braucht die versionierte Einwilligung aus UX14), „Jetzt
herunterladen“ in der Fertig-Mail (UX13), „Nochmal bearbeiten“ im ⋯-Menü
der Projekt-Kacheln (UX12).

## 14. Speicherregel: 30 Tage bearbeiten, 90 Tage fertiges Video (`CLEO_STORAGE_RULE`)

Für alle Pläne gleich:

- **30 Tage ab dem Upload** kann ein Projekt bearbeitet und exportiert
  werden. Danach gehen die Aufnahme und alles, was nur der Editor braucht
  (Arbeitsdateien, Transkript, Schnitte, Vorschau). Wurde es exportiert,
  bleibt das fertige Video mit Vorschaubild, Titel, Post-Text und
  Untertitel-Dateien.
- **90 Tage nach dem letzten erfolgreichen Export** geht das Projekt ganz.
  Nie exportiert: am Ende der 30 Tage.
- **Niemand verliert Zeit:** ein Projekt, das beim Einschalten schon da
  ist, behält das spätere von beiden Daten — dem bisher zugesagten (letzte
  Änderung + 14/30/90 Tage je Plan) und dem neuen.
- **Es gilt der gezeigte Tag, nicht die Minute.** Beide Daten haben eine
  Stunde Zugabe, damit 30 Tage auch dann 30 sind, wenn im Herbst die Uhren
  zurückgestellt werden. Wiederöffnen und
  Exportieren geht, bis dieser Tag beim Kunden vorbei ist: die App macht
  um Mitternacht seiner Zeit zu, der Server 26 Stunden nach dem Datum
  (410 `media_expired`). **Gelöscht wird erst nach 36 Stunden.** Ein
  Export, der vorher begann und abbrach (Fehler, Neustart), darf bis zum
  Löschen nochmal starten.
- Läuft gerade eine Analyse oder ein Export, wartet der Lauf, bis sie
  fertig sind. Ein zum Bearbeiten geöffnetes Projekt mit früherem Export
  wird wieder „fertig“ mit diesem Export.

| Variable (Railway) | Default | Wirkung |
|---|---|---|
| `CLEO_STORAGE_RULE` | `on` (`STORAGE_RULE_DEFAULT` in `backend/jobs.py`) | `off`: die alte Regel, 14/30/90 Tage nach der letzten Änderung. `report`: die neuen Daten gelten und stehen in den Antworten, **gelöscht wird nichts**, auch nicht nach der alten Regel; jeder Lauf schreibt ins Log, was er löschen würde. `on`: löscht. Jeder andere Wert zählt als `report` |
| `CLEO_EDIT_DAYS` | `30` | Tage zum Bearbeiten, ab dem Upload. Unsinn, 0 und weniger zählen als 30. Vorsicht: ein kleinerer Wert gilt sofort auch für vorhandene Projekte |
| `CLEO_KEEP_DAYS` | `90` | Tage für das fertige Video, ab dem letzten erfolgreichen Export. Unsinn, 0 und weniger zählen als 90. Vorsicht wie oben |
| `CLEO_RETENTION_DAYS` | leer | Notbremse für beide Regeln: `0` = kein Projekt wird je gelöscht (`GET /config` meldet dann `"storage": null`) |

In den Antworten: `edit_until` und `keep_until` (Unix-Sekunden,
`keep_until` ist `null` ohne Export) an `GET /jobs/{id}`, den Statuszeilen
und der Projektliste; `GET /config` → `"storage": {"edit_days": 30,
"keep_days": 90}`. Bei `off` fehlen die beiden Felder und `storage` ist
`null`. `expires_at` bleibt und heißt: dann geht das ganze Projekt.

### 14.1 Einschalten — Schritt für Schritt

Was gilt, steht im Code (`STORAGE_RULE_DEFAULT` in `backend/jobs.py`); auf
Railway muss nichts gesetzt werden. Eine gesetzte Variable geht vor und
startet das Backend neu (10.1).

1. **Code mit der Vorgabe `off`** (erledigt, Dezember 2026). Ab da merkt
   sich jedes Projekt, wann sein letzter Export fertig war. Ein eigener
   Deploy, weil beim nächsten der alte Container noch kurz weiterläuft:
   der muss die Regel schon kennen.
2. **Website** (erledigt, mit Schritt 1): Projektliste,
   Vorschau und Einstellungen richten sich nach dem Backend
   (`GET /config`, `storage`). AGB (§ 7) und Datenschutzerklärung (§ 4)
   nennen fest 30 und 90 Tage (`STORAGE_DAYS` in `web/src/lib/legal.ts`;
   wer `CLEO_EDIT_DAYS` oder `CLEO_KEEP_DAYS` ändert, ändert sie mit).
3. **Vorgabe `report`** (erledigt, ab dem 23. Dezember 2026). Direkt nach dem
   Start und dann stündlich steht im Log eine Zeile:
   `[retention] storage rule report: would delete never_exported 3 project(s) 5123456789 bytes, editing_over 5 project(s) 9123456789 bytes, video_over 0 project(s) 0 bytes`
   — nie exportierte Projekte, die ganz gehen; exportierte, deren Aufnahme
   geht; Projekte, deren fertiges Video geht. Dieselben Zahlen druckt der
   Workflow „Ops inspect“ (Actions) unter „storage rule“, ohne Blick ins
   Log.
4. **Zwei, drei Tage beobachten** (erledigt, am 25. Dezember 2026 war noch
   nichts fällig), nicht länger: solange löscht keine
   Regel, der Speicher wächst. Die Zahlen sollen zu dem passen, was du
   erwartest (Projekte, deren Datum mehr als 36 Stunden vorbei ist), und
   die Fehlerzeile aus 14.2 soll nicht kommen. Zwei Projekte in der App
   ansehen: ein frisches, ein älteres mit späterem Datum. Prüfen, dass das
   nächtliche Backup da ist (Log `[backup] Postgres backup uploaded to
   R2: …`, 8.4).
5. **Vorgabe `on`** (jetzt, seit dem 25. Dezember 2026; ein Wort in
   `backend/jobs.py`, ohne Deploy geht auch
   `CLEO_STORAGE_RULE=on` auf Railway). Der erste Lauf direkt nach dem
   Start löscht das, was die letzte `report`-Zeile nannte. Log:
   `[retention] storage rule on: deleted …` (gleiche Form; nur wenn etwas
   ging). Danach ein exportiertes Projekt prüfen, dessen 30 Tage vorbei
   sind: Ansehen, Download und Untertitel-Dateien gehen, „Weiter
   bearbeiten“ ist grau und sagt „Ging bis …“.

### 14.2 So wird gelöscht

Eine Aufnahme geht nur, wenn das fertige Video wirklich da ist. Dann sagt
die Datenbank in **einem** Schritt, dass das Bearbeiten vorbei ist (nur
wenn das Datum dann noch vorbei ist und nichts läuft), und nimmt die
Dateien in die Warteschlange `media_gc` auf. Ab da nimmt sie keine
Änderung, keinen Export und kein Wiederöffnen mehr an. Danach gehen die
Dateien — in R2, im lokalen Medien-Ordner und auf dem Volume, wenn das
Projekt noch von dort ist. Bricht ein Lauf ab, macht die Warteschlange
(alle 5 min) bzw. der nächste Lauf weiter; ein zweiter Durchgang gut zwei
Stunden später nimmt mit, was gerade noch gespeichert wurde. Der Auftrag
fasst `r<n>/` (die Exporte) nie an. Auf Modal liegt nichts von einem
Projekt. Der wöchentliche Waisen-Check (10.7, wenn eingeschaltet) sieht
bei solchen Projekten nach, ob noch etwas von der Aufnahme übrig ist. Die
nächtlichen Datenbank-Backups enthalten das Transkript noch höchstens 15
Tage (8.4), wie bei jedem gelöschten Projekt.

Scheitert ein Projekt, steht `[retention] storage rule: N project(s)
failed (…), tried again at the next sweep` im Log (Fehler-Level); die
anderen gehen trotzdem. `FinishedVideoMissing` in der Klammer heißt: das
fertige Video fehlt im Speicher (oder bei einem alten Projekt auf dem
Volume), die Aufnahme bleibt deshalb liegen — bis auch die 90 Tage des
fertigen Videos vorbei sind.

### 14.3 Zurück

- **Etwas stimmt nicht:** `CLEO_STORAGE_RULE=report`. Es wird nichts mehr
  gelöscht, die gezeigten Daten gelten weiter. `off` hält dagegen nichts
  an: dann löscht wieder die alte Regel. Projekte, für die die
  Speicherregel schon galt, behalten auch dann mindestens ihr gezeigtes
  Datum.
- **Gar nichts mehr löschen, nach keiner Regel:** `CLEO_RETENTION_DAYS=0`.
- **Code von vor dieser Version zurückholen** (Railway → Redeploy): vorher
  `CLEO_RETENTION_DAYS=0` setzen. Der alte Code kennt die neuen Daten
  nicht und löscht 14/30/90 Tage nach der letzten Änderung, auch ein
  Video, dem 90 Tage zugesagt sind. `[media] GC STUCK — jobs/…/edit/` in
  seinem Log ist harmlos und erledigt sich nach dem Vorwärts-Deploy.
- **Gelöschtes kommt nicht zurück.** Nach einem zurückgespielten
  Datenbank-Backup stehen Projekte, deren Bearbeitung seitdem endete,
  kurz wieder offen da; ihre Aufnahme fehlt. Der nächste Lauf schließt
  sie.
