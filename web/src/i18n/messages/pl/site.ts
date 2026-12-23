import type { SiteKey } from "../en";

export const plSite: Partial<Record<SiteKey, string>> = {
  /* ── Search and share: the landing's title and description ── */
  "site.meta.title": "CleoCuts: edytor wideo sterowany głosem do krótkich filmów",
  "site.meta.description":
    "Nagrywaj telefonem i mów do Cleo: po nieudanym ujęciu powiedz „Cleo cut”. CleoCuts usuwa nieudane ujęcia, pauzy i wtrącenia, a potem oddaje film 9:16 z napisami.",

  // ── site.* (Landing) ─────────────────────────────────────────────────
  "site.header.homeAria": "Strona główna CleoCuts",
  "site.header.openEditor": "Otwórz edytor",

  "site.footer.editor": "Edytor",
  "site.footer.library": "Biblioteka",
  "site.footer.imprint": "Nota prawna",
  "site.footer.privacy": "Prywatność",
  "site.footer.terms": "Regulamin",
  "site.footer.pricing": "Cennik",

  "site.pricing.title": "Wszystko w cenie.\nTy wybierasz minuty.",
  "site.pricing.subtitle": "Liczy się długość filmów, które przesyłasz, minimum 1\u00a0minuta na film.",
  "site.pricing.recommended": "Polecany",
  "site.pricing.current": "Twój obecny plan",
  "site.pricing.unavailable": "Jeszcze niedostępny",
  "site.pricing.minutes": "{minutes} minut",
  "site.pricing.perMonth": "miesięcznie",
  "site.pricing.videos": "około {short} krótkich albo {long} długich filmów",
  "site.pricing.videosKey": "Krótki: 3 minuty nagrania. Długi: 30 minut nagrania.",
  "site.pricing.continue": "Dalej z planem {plan}",
  "site.pricing.note": "Możesz zrezygnować co miesiąc. Ceny zawierają VAT.",
  "site.pricing.every": "W każdym planie",
  "site.pricing.exports": "3 eksporty na film",
  "site.pricing.exportsText": "Potem nadal możesz pobierać gotowy film, ale nie wyeksportujesz go ponownie.",
  "site.pricing.edit": "30 dni na edycję",
  "site.pricing.editText": "Gotowy film zostaje przez 90 dni od ostatniego eksportu.",
  "site.pricing.length": "Do 60 minut na film",
  "site.pricing.lengthText": "W 1080p przy 30\u00a0kl./s. Wszystko inne do 30\u00a0minut. Maksymalnie 10\u00a0GB.",
  "site.pricing.all": "Wszystkie style napisów i komendy głosowe",
  "site.pricing.allText": "Eksport w 720p lub 1080p.",
  "site.pricing.loadFailed": "Nie udało się wczytać planów. Spróbuj ponownie za chwilę.",
  "site.pricing.testMode": "Tryb testowy — bez prawdziwych płatności",
  "site.pricing.notStarted": "Jeszcze niepubliczne: sprzedaż jeszcze się nie zaczęła.",
  "site.pricing.betaTitle": "Zamknięta beta",
  "site.pricing.betaBody": "Nie ma jeszcze planów do kupienia.",

  "library.header.homeAria": "Edytor CleoCuts",
  "library.header.title": "Biblioteka",
  "library.header.newProject": "Nowy projekt",

  "library.count.one": "{count} projekt",
  "library.count.other": "{count} projektów",
  "library.confirmDelete": "Usunąć ten projekt na stałe? Film i wszystkie zmiany zostaną usunięte z naszych serwerów.",
  "library.deleteFailed": "Nie udało się teraz usunąć. Spróbuj za chwilę.",

  "library.empty.title": "Twoja biblioteka jest pusta",
  "library.empty.body":
    "Każdy zakończony film pojawia się tutaj. Możesz go pobrać ponownie, zgrać napisy i udostępnić klipy hookowe w każdej chwili.",
  "library.empty.cta": "Zacznij swój pierwszy projekt",

  "library.card.playAria": "Odtwórz podgląd {name}",
  "library.card.noPreview": "brak podglądu",
  "library.card.customPreset": "Własne",
  "library.card.deleteAria": "Usuń projekt",
  "library.card.expiresDays": "Automatyczne usunięcie za {n} dni",
  "library.card.expiresSoon": "Usunięcie w ciągu 24 godzin",
  "library.card.expired": "Wygasło — pliki zostały usunięte",
  "library.card.hooks.one": "{count} hook",
  "library.card.hooks.other": "{count} hooków",
  "library.card.hookSeconds": "{seconds}s",
  "library.card.caption": "Opis",
  "library.card.copy": "kopiuj",
  "library.card.copied": "skopiowano",

  "library.format.primary": "Główny montaż",
  "library.format.hook": "Klip hookowy {n}",

  "library.time.justNow": "przed chwilą",
  "library.time.minutesAgo": "{n} min temu",
  "library.time.hoursAgo": "{n} godz. temu",
  "library.time.daysAgo": "{n} dni temu",

  "common.videoModal.closeAria": "Zamknij podgląd",
  "common.videoModal.close": "Zamknij",
  "common.videoModal.dialogLabel": "Podgląd filmu",

  "common.auth.signIn": "Zaloguj się",
  "common.auth.account": "Konto",
  "common.auth.pricing": "Cennik",
  "common.language": "Język",
  "common.footer.legalAria": "Informacje prawne",
  "legal.onlyDeEn":
    "Ta strona jest dostępna tylko po niemiecku i angielsku. Czytasz wersję angielską.",
  "legal.termsKeyPoints":
    "Ważne: przesyłając film, potwierdzasz, że masz co najmniej 16 lat i prawa do swojego filmu (punkty 3 i 5).",
  "common.backHome": "Wróć na stronę główną",
  "common.notFound.title": "Nie znaleziono strony",
  "common.notFound.body": "Ta strona nie istnieje albo została przeniesiona.",
  "common.accountDeleted.title": "Twoje konto zostało usunięte",
  "common.accountDeleted.body": "Projekty i filmy też. Jeśli jest ich dużo, potrwa to jeszcze kilka minut. Dzieje się samo.",
  "common.accountDeleted.plan": "Twój plan się skończył i nic więcej nie zostanie pobrane. Dostaniesz o tym e\u2011mail.",
  "common.error.title": "Coś poszło nie tak",
  "common.error.body": "Nie udało się wyświetlić tej strony. Spróbuj ponownie.",
  "common.error.retry": "Spróbuj ponownie",
  "common.error.ref": "Identyfikator błędu: {id}",
};
