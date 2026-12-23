import type { SiteKey } from "../en";

export const trSite: Partial<Record<SiteKey, string>> = {
  /* ── Search and share: the landing's title and description ── */
  "site.meta.title": "CleoCuts: kısa videolar için sesle kontrol edilen video editörü",
  "site.meta.description":
    "Telefonunla çek ve Cleo ile konuş: bozuk bir çekimden sonra “Cleo cut” de. CleoCuts bozuk çekimleri, duraklamaları ve dolgu kelimelerini siler, sana altyazılı bir 9:16 video verir.",

  // ── site.* (Landing) ─────────────────────────────────────────────────
  "site.header.homeAria": "CleoCuts ana sayfa",
  "site.header.openEditor": "Editörü aç",

  "site.footer.editor": "Editör",
  "site.footer.library": "Kütüphane",
  "site.footer.imprint": "Yasal bilgiler",
  "site.footer.privacy": "Gizlilik",
  "site.footer.terms": "Koşullar",
  "site.footer.pricing": "Fiyatlandırma",

  /* ── Pricing page ── */
  "site.pricing.title": "Her şey dahil.\nDakikaları sen seç.",
  "site.pricing.subtitle": "Yüklediğin videoların süresi sayılır, video başına en az 1\u00a0dakika.",
  "site.pricing.recommended": "Önerilen",
  "site.pricing.current": "Mevcut planın",
  "site.pricing.unavailable": "Henüz mevcut değil",
  "site.pricing.minutes": "{minutes} dakika",
  "site.pricing.perMonth": "aylık",
  "site.pricing.videos": "yaklaşık {short} kısa veya {long} uzun video",
  "site.pricing.videosKey": "Kısa: 3 dakika çekim. Uzun: 30 dakika çekim.",
  "site.pricing.continue": "{plan} ile devam et",
  "site.pricing.note": "Her ay iptal edebilirsin. Fiyatlara KDV dahildir.",
  "site.pricing.every": "Her planda",
  "site.pricing.exports": "Video başına 3 dışa aktarma",
  "site.pricing.exportsText": "Sonrasında bitmiş videoyu indirmeye devam edebilirsin, ama yeniden dışa aktaramazsın.",
  "site.pricing.edit": "Düzenlemek için 30 gün",
  "site.pricing.editText": "Bitmiş video, son dışa aktarmadan sonra 90 gün kalır.",
  "site.pricing.length": "Video başına en fazla 60 dakika",
  "site.pricing.lengthText": "1080p, 30\u00a0fps ile. Diğer her şey en fazla 30\u00a0dakika. En fazla 10\u00a0GB.",
  "site.pricing.all": "Tüm altyazı stilleri ve sesli komutlar",
  "site.pricing.allText": "Dışa aktarma 720p veya 1080p olur.",
  "site.pricing.loadFailed": "Planlar yüklenemedi. Lütfen birazdan tekrar dene.",
  "site.pricing.testMode": "Test modu — gerçek ödeme yok",
  "site.pricing.notStarted": "Henüz herkese açık değil: Satış daha başlamadı.",
  "site.pricing.betaTitle": "Kapalı beta",
  "site.pricing.betaBody": "Henüz satın alabileceğin bir plan yok.",

  "library.header.homeAria": "CleoCuts editörü",
  "library.header.title": "Kütüphane",
  "library.header.newProject": "Yeni proje",

  "library.count.one": "{count} proje",
  "library.count.other": "{count} proje",
  "library.confirmDelete": "Bu proje kalıcı olarak silinsin mi? Video ve tüm düzenlemeler sunucularımızdan kaldırılır.",
  "library.deleteFailed": "Şu anda silinemedi. Birazdan tekrar dene.",

  "library.empty.title": "Kütüphanen boş",
  "library.empty.body":
    "Bitirdiğin her video burada görünür. İstediğin zaman yeniden indirebilir, altyazılarını alabilir ve hook kliplerini paylaşabilirsin.",
  "library.empty.cta": "İlk projeni başlat",

  "library.card.playAria": "{name} önizlemesini oynat",
  "library.card.noPreview": "önizleme yok",
  "library.card.customPreset": "Özel",
  "library.card.deleteAria": "Projeyi sil",
  "library.card.expiresDays": "{n} gün içinde otomatik silinecek",
  "library.card.expiresSoon": "24 saat içinde silinecek",
  "library.card.expired": "Süresi doldu — dosyalar silindi",
  "library.card.hooks.one": "{count} hook",
  "library.card.hooks.other": "{count} hook",
  "library.card.hookSeconds": "{seconds}sn",
  "library.card.caption": "Açıklama",
  "library.card.copy": "kopyala",
  "library.card.copied": "kopyalandı",

  "library.format.primary": "Ana kurgu",
  "library.format.hook": "Hook klip {n}",

  "library.time.justNow": "az önce",
  "library.time.minutesAgo": "{n}dk önce",
  "library.time.hoursAgo": "{n}sa önce",
  "library.time.daysAgo": "{n}g önce",

  "common.videoModal.closeAria": "Önizlemeyi kapat",
  "common.videoModal.close": "Kapat",
  "common.videoModal.dialogLabel": "Video önizlemesi",
  "common.auth.signIn": "Giriş yap",
  "common.auth.account": "Hesap",
  "common.auth.pricing": "Fiyatlandırma",
  "common.language": "Dil",
  "common.footer.legalAria": "Yasal bilgiler",
  "legal.onlyDeEn":
    "Bu sayfa yalnızca Almanca ve İngilizce olarak mevcut. İngilizce sürümünü okuyorsun.",
  "legal.termsKeyPoints":
    "Önemli: Yükleyerek en az 16 yaşında olduğunu ve videonun haklarına sahip olduğunu onaylarsın (3. ve 5. maddeler).",
  "common.backHome": "Ana sayfaya dön",
  "common.notFound.title": "Sayfa bulunamadı",
  "common.notFound.body": "Bu sayfa yok ya da taşındı.",
  "common.accountDeleted.title": "Hesabın silindi",
  "common.accountDeleted.body": "Projelerin ve videoların da. Sayıları çoksa birkaç dakika daha sürer. Kendiliğinden olur.",
  "common.accountDeleted.plan": "Planın bitti, artık ödeme alınmayacak. Bununla ilgili bir e\u2011posta alacaksın.",
  "common.error.title": "Bir şeyler ters gitti",
  "common.error.body": "Bu sayfa gösterilemedi. Lütfen tekrar dene.",
  "common.error.retry": "Tekrar dene",
  "common.error.ref": "Hata referansı: {id}",
};
