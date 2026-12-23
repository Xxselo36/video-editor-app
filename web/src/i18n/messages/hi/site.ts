import type { SiteKey } from "../en";

export const hiSite: Partial<Record<SiteKey, string>> = {
  /* ── Search and share: the landing's title and description ── */
  "site.meta.title": "CleoCuts: छोटे वीडियो के लिए आवाज़ से चलने वाला वीडियो एडिटर",
  "site.meta.description":
    "फ़ोन पर रिकॉर्ड करें और Cleo से बात करें: ख़राब टेक के बाद “Cleo cut” बोलें। CleoCuts ख़राब टेक, ठहराव और फ़िलर शब्द हटाता है और कैप्शन वाला 9:16 वीडियो लौटाता है।",

  // ── site.* (Landing) ─────────────────────────────────────────────────
  "site.header.homeAria": "CleoCuts होम",
  "site.header.openEditor": "एडिटर खोलें",

  "site.footer.editor": "एडिटर",
  "site.footer.library": "लाइब्रेरी",
  "site.footer.imprint": "इम्प्रिंट",
  "site.footer.privacy": "प्राइवेसी",
  "site.footer.terms": "शर्तें",
  "site.footer.pricing": "प्राइसिंग",

  "site.pricing.title": "सब कुछ शामिल।\nमिनट आप चुनें।",
  "site.pricing.subtitle":
    "आप जो वीडियो अपलोड करते हैं, उनकी लंबाई गिनी जाती है, हर वीडियो के लिए कम से कम 1\u00a0मिनट।",
  "site.pricing.recommended": "सुझाया गया",
  "site.pricing.current": "आपका मौजूदा प्लान",
  "site.pricing.unavailable": "अभी उपलब्ध नहीं",
  "site.pricing.minutes": "{minutes} मिनट",
  "site.pricing.perMonth": "प्रति महीना",
  "site.pricing.videos": "करीब {short} छोटे या {long} लंबे वीडियो",
  "site.pricing.videosKey": "छोटा: 3 मिनट की रिकॉर्डिंग। लंबा: 30 मिनट की रिकॉर्डिंग।",
  "site.pricing.continue": "{plan} के साथ आगे बढ़ें",
  "site.pricing.note": "हर महीने कैंसिल कर सकते हैं। कीमतों में VAT शामिल है।",
  "site.pricing.every": "हर प्लान में",
  "site.pricing.exports": "हर वीडियो के 3 एक्सपोर्ट",
  "site.pricing.exportsText": "उसके बाद आप तैयार वीडियो डाउनलोड कर सकते हैं, पर दोबारा एक्सपोर्ट नहीं कर सकते।",
  "site.pricing.edit": "एडिट करने के लिए 30 दिन",
  "site.pricing.editText": "तैयार वीडियो आखिरी एक्सपोर्ट के बाद 90 दिन तक रहता है।",
  "site.pricing.length": "हर वीडियो 60 मिनट तक",
  "site.pricing.lengthText": "30\u00a0fps पर 1080p में। बाकी सब 30\u00a0मिनट तक। ज़्यादा से ज़्यादा 10\u00a0GB।",
  "site.pricing.all": "सभी कैप्शन स्टाइल और वॉइस कमांड्स",
  "site.pricing.allText": "एक्सपोर्ट 720p या 1080p में होता है।",
  "site.pricing.loadFailed": "प्लान लोड नहीं हो पाए। कृपया थोड़ी देर में फिर कोशिश करें।",
  "site.pricing.testMode": "टेस्ट मोड — कोई असली पेमेंट नहीं",
  "site.pricing.notStarted": "अभी सबके लिए नहीं: बिक्री अभी शुरू नहीं हुई है।",
  "site.pricing.betaTitle": "क्लोज़्ड बीटा",
  "site.pricing.betaBody": "अभी ख़रीदने के लिए कोई प्लान नहीं है।",

  "library.header.homeAria": "CleoCuts एडिटर",
  "library.header.title": "लाइब्रेरी",
  "library.header.newProject": "नया प्रोजेक्ट",

  "library.count.one": "{count} प्रोजेक्ट",
  "library.count.other": "{count} प्रोजेक्ट्स",
  "library.confirmDelete": "क्या इस प्रोजेक्ट को हमेशा के लिए डिलीट करें? वीडियो और सभी एडिट्स हमारे सर्वर से हटा दिए जाएंगे।",
  "library.deleteFailed": "अभी डिलीट नहीं हो सका। थोड़ी देर में फिर कोशिश करें।",

  "library.empty.title": "आपकी लाइब्रेरी खाली है",
  "library.empty.body":
    "आपका हर पूरा हुआ वीडियो यहां दिखेगा। आप इसे कभी भी फिर से डाउनलोड कर सकते हैं, अपने कैप्शन ले सकते हैं और हुक क्लिप्स शेयर कर सकते हैं।",
  "library.empty.cta": "अपना पहला प्रोजेक्ट शुरू करें",

  "library.card.playAria": "{name} का प्रीव्यू चलाएं",
  "library.card.noPreview": "कोई प्रीव्यू नहीं",
  "library.card.customPreset": "कस्टम",
  "library.card.deleteAria": "प्रोजेक्ट डिलीट करें",
  "library.card.expiresDays": "{n} दिनों में अपने-आप डिलीट होगा",
  "library.card.expiresSoon": "24 घंटों के अंदर डिलीट होगा",
  "library.card.expired": "समय समाप्त — फ़ाइलें डिलीट हो गईं",
  "library.card.hooks.one": "{count} हुक",
  "library.card.hooks.other": "{count} हुक्स",
  "library.card.hookSeconds": "{seconds}सेकंड",
  "library.card.caption": "कैप्शन",
  "library.card.copy": "कॉपी करें",
  "library.card.copied": "कॉपी हो गया",

  "library.format.primary": "मेन एडिट",
  "library.format.hook": "हुक क्लिप {n}",

  "library.time.justNow": "अभी",
  "library.time.minutesAgo": "{n} मिनट पहले",
  "library.time.hoursAgo": "{n} घंटे पहले",
  "library.time.daysAgo": "{n} दिन पहले",

  "common.videoModal.closeAria": "प्रीव्यू बंद करें",
  "common.videoModal.close": "बंद करें",
  "common.videoModal.dialogLabel": "वीडियो प्रीव्यू",

  "common.auth.signIn": "साइन इन करें",
  "common.auth.account": "अकाउंट",
  "common.auth.pricing": "प्राइसिंग",
  "common.language": "भाषा",
  "common.footer.legalAria": "कानूनी जानकारी",
  "legal.onlyDeEn":
    "यह पेज सिर्फ़ जर्मन और अंग्रेज़ी में उपलब्ध है। आप अंग्रेज़ी संस्करण पढ़ रहे हैं।",
  "legal.termsKeyPoints":
    "ज़रूरी: अपलोड करके आप पुष्टि करते हैं कि आपकी उम्र कम से कम 16 साल है और आपके पास अपने वीडियो के अधिकार हैं (खंड 3 और 5)।",
  "common.backHome": "होम पर वापस जाएं",
  "common.notFound.title": "पेज नहीं मिला",
  "common.notFound.body": "यह पेज मौजूद नहीं है या कहीं और चला गया है।",
  "common.accountDeleted.title": "आपका अकाउंट हटा दिया गया है",
  "common.accountDeleted.body": "आपके प्रोजेक्ट और वीडियो भी। ज़्यादा हों, तो इसमें कुछ मिनट और लगेंगे। यह अपने आप होता है।",
  "common.accountDeleted.plan": "आपका प्लान खत्म हो गया है, अब और कुछ नहीं काटा जाएगा। इसके बारे में आपको ईमेल मिलेगा।",
  "common.error.title": "कुछ गड़बड़ हो गई",
  "common.error.body": "यह पेज दिखाया नहीं जा सका। कृपया फिर से कोशिश करें।",
  "common.error.retry": "फिर कोशिश करें",
  "common.error.ref": "एरर रेफ़रेंस: {id}",
};
