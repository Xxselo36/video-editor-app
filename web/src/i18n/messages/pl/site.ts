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

  "site.pricing.title": "Prosty cennik",
  "site.pricing.subtitle": "Płać co miesiąc za minuty wgrywanych filmów. Możesz zrezygnować w każdej chwili.",
  "site.pricing.perMonth": "/ mies.",
  "site.pricing.perYear": "/ rok",
  "site.pricing.priceAtCheckout": "Cena widoczna przy płatności",
  "site.pricing.popular": "Najpopularniejszy",
  "site.pricing.minutes": "{minutes} min wideo miesięcznie",
  "site.pricing.retention": "Projekty przechowywane przez {days} dni",
  "site.pricing.featureWorkflows": "Wszystkie workflowy i style napisów",
  "site.pricing.featureVoice": "Komendy głosowe i czyszczenie przez AI",
  "site.pricing.choose": "Wybierz {plan}",
  "site.pricing.current": "Twój obecny plan",
  "site.pricing.manage": "Zarządzaj subskrypcją",
  "site.pricing.switch": "Przejdź na {plan}",
  "site.pricing.unavailable": "Jeszcze niedostępny",
  "site.pricing.redirecting": "Otwieranie płatności…",
  "site.pricing.checkoutFailed": "Nie udało się otworzyć płatności. Spróbuj ponownie za chwilę.",
  "site.pricing.loadFailed": "Nie udało się wczytać planów. Spróbuj ponownie za chwilę.",
  "site.pricing.minutesHint":
    "Minuty to łączna długość wgrywanych filmów. Niewykorzystane minuty nie przechodzą na kolejny miesiąc.",
  "site.pricing.vatNote":
    "Ceny zawierają VAT. Link (firma Stripe) jest naszym Merchant of Record: pobiera opłaty, rozlicza VAT i wysyła ci faktury.",
  "site.pricing.testMode": "Tryb testowy — bez prawdziwych płatności",
  "site.pricing.testersOnly": "Planów nie można jeszcze kupić — płatność działa w trybie testowym, tylko dla zaproszonych testerów.",
  "site.pricing.betaTitle": "Bezpłatnie w czasie otwartej bety",
  "site.pricing.betaBody":
    "W czasie bety korzystasz z CleoCuts bezpłatnie. Płatne plany z większą liczbą minut pojawią się wkrótce.",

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
  "common.error.title": "Coś poszło nie tak",
  "common.error.body": "Nie udało się wyświetlić tej strony. Spróbuj ponownie.",
  "common.error.retry": "Spróbuj ponownie",
  "common.error.ref": "Identyfikator błędu: {id}",
};
