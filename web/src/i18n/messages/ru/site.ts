import type { SiteKey } from "../en";

export const ruSite: Partial<Record<SiteKey, string>> = {
  /* ── Search and share: the landing's title and description ── */
  "site.meta.title": "CleoCuts: видеоредактор с голосовым управлением для коротких видео",
  "site.meta.description":
    "Снимай на телефон и говори с Cleo: после неудачного дубля скажи «Cleo cut». CleoCuts убирает неудачные дубли, паузы и слова-паразиты и возвращает видео 9:16 с субтитрами.",

  // ── site.* (Landing) ─────────────────────────────────────────────────
  "site.header.homeAria": "CleoCuts — на главную",
  "site.header.openEditor": "Открыть редактор",

  "site.footer.editor": "Редактор",
  "site.footer.library": "Библиотека",
  "site.footer.imprint": "Реквизиты",
  "site.footer.privacy": "Конфиденциальность",
  "site.footer.terms": "Условия",
  "site.footer.pricing": "Цены",

  // ── Pricing page ────────────────────────────────────────────────────
  "site.pricing.title": "Всё включено.\nТы выбираешь минуты.",
  "site.pricing.subtitle": "Считается длина видео, которые ты загружаешь, минимум 1\u00a0минута за видео.",
  "site.pricing.recommended": "Рекомендуем",
  "site.pricing.current": "Твой текущий тариф",
  "site.pricing.unavailable": "Пока недоступно",
  "site.pricing.minutes": "{minutes} минут",
  "site.pricing.perMonth": "в месяц",
  "site.pricing.videos": "коротких видео: около {short}, или длинных: около {long}",
  "site.pricing.videosKey": "Короткое: 3 минуты съёмки. Длинное: 30 минут съёмки.",
  "site.pricing.continue": "Продолжить с {plan}",
  "site.pricing.note": "Отменить можно в любой месяц. Цены с НДС.",
  "site.pricing.every": "В каждом тарифе",
  "site.pricing.exports": "3 экспорта на видео",
  "site.pricing.exportsText": "После этого готовое видео можно скачивать, но экспортировать заново уже нельзя.",
  "site.pricing.edit": "30 дней на редактирование",
  "site.pricing.editText": "Готовое видео хранится 90 дней после последнего экспорта.",
  "site.pricing.length": "До 60 минут на видео",
  "site.pricing.lengthText": "В 1080p при 30\u00a0кадр/с. Всё остальное до 30\u00a0минут. Не больше 10\u00a0ГБ.",
  "site.pricing.all": "Все стили субтитров и голосовые команды",
  "site.pricing.allText": "Экспорт в 720p или 1080p.",
  "site.pricing.loadFailed": "Не удалось загрузить тарифы. Попробуй ещё раз через минуту.",
  "site.pricing.testMode": "Тестовый режим — без реальных платежей",
  "site.pricing.notStarted": "Пока не для всех: продажи ещё не начались.",
  "site.pricing.betaTitle": "Закрытая бета",
  "site.pricing.betaBody": "Тарифов в продаже пока нет.",

  "library.header.homeAria": "Редактор CleoCuts",
  "library.header.title": "Библиотека",
  "library.header.newProject": "Новый проект",

  "library.count.one": "{count} проект",
  "library.count.other": "{count} проектов",
  "library.confirmDelete": "Удалить проект навсегда? Видео и все правки будут удалены с наших серверов.",
  "library.deleteFailed": "Сейчас не удалось удалить. Попробуй чуть позже.",

  "library.empty.title": "Твоя библиотека пуста",
  "library.empty.body":
    "Здесь появится каждое готовое видео. Ты всегда можешь скачать его снова, взять субтитры и поделиться хук-клипами.",
  "library.empty.cta": "Начни свой первый проект",

  "library.card.playAria": "Воспроизвести превью «{name}»",
  "library.card.noPreview": "нет превью",
  "library.card.customPreset": "Свой вариант",
  "library.card.deleteAria": "Удалить проект",
  "library.card.expiresDays": "Автоудаление через {n} дн.",
  "library.card.expiresSoon": "Удалится в течение 24 часов",
  "library.card.expired": "Срок истёк — файлы удалены",
  "library.card.hooks.one": "{count} хук",
  "library.card.hooks.other": "{count} хуков",
  "library.card.hookSeconds": "{seconds} сек",
  "library.card.caption": "Описание",
  "library.card.copy": "копировать",
  "library.card.copied": "скопировано",

  "library.format.primary": "Основной монтаж",
  "library.format.hook": "Хук-клип {n}",

  "library.time.justNow": "только что",
  "library.time.minutesAgo": "{n} мин назад",
  "library.time.hoursAgo": "{n} ч назад",
  "library.time.daysAgo": "{n} дн назад",

  "common.videoModal.closeAria": "Закрыть превью",
  "common.videoModal.close": "Закрыть",
  "common.videoModal.dialogLabel": "Превью видео",

  // ── Accounts (header, all pages) ────────────────────────────────────
  "common.auth.signIn": "Войти",
  "common.auth.account": "Аккаунт",
  "common.auth.pricing": "Цены",
  "common.language": "Язык",
  "common.footer.legalAria": "Правовая информация",
  "legal.onlyDeEn":
    "Эта страница доступна только на немецком и английском. Ты читаешь английскую версию.",
  "legal.termsKeyPoints":
    "Важно: загружая видео, ты подтверждаешь, что тебе не меньше 16 лет и у тебя есть права на своё видео (разделы 3 и 5).",
  "common.backHome": "На главную",
  "common.notFound.title": "Страница не найдена",
  "common.notFound.body": "Такой страницы нет, или она переехала.",
  "common.accountDeleted.title": "Твой аккаунт удалён",
  "common.accountDeleted.body": "Проекты и видео тоже. Если их много, это займёт ещё несколько минут. Всё произойдёт само.",
  "common.accountDeleted.plan": "Твой тариф закончился, больше ничего не спишется. Об этом придёт письмо.",
  "common.error.title": "Что-то пошло не так",
  "common.error.body": "Не удалось показать эту страницу. Попробуй ещё раз.",
  "common.error.retry": "Попробовать снова",
  "common.error.ref": "Код ошибки: {id}",
};
