import type { SiteKey } from "../en";

export const idSite: Partial<Record<SiteKey, string>> = {
  /* ── Search and share: the landing's title and description ── */
  "site.meta.title": "CleoCuts: editor video dengan kendali suara untuk video pendek",
  "site.meta.description":
    "Rekam pakai HP dan ngobrol dengan Cleo: ucapkan “Cleo cut” setelah take yang gagal. CleoCuts menghapus take gagal, jeda, dan kata pengisi, lalu mengembalikan video 9:16 dengan teks.",

  // ── site.* (Landing) ─────────────────────────────────────────────────
  "site.header.homeAria": "Beranda CleoCuts",
  "site.header.openEditor": "Buka editor",

  "site.footer.editor": "Editor",
  "site.footer.library": "Perpustakaan",
  "site.footer.imprint": "Imprint",
  "site.footer.privacy": "Privasi",
  "site.footer.terms": "Ketentuan",
  "site.footer.pricing": "Harga",

  /* ── Pricing page ── */
  "site.pricing.title": "Harga yang simpel",
  "site.pricing.subtitle": "Bayar bulanan sesuai menit video yang kamu unggah. Bisa berhenti kapan saja.",
  "site.pricing.perMonth": "/ bulan",
  "site.pricing.perYear": "/ tahun",
  "site.pricing.priceAtCheckout": "Harga ditampilkan saat checkout",
  "site.pricing.popular": "Paling populer",
  "site.pricing.minutes": "{minutes} menit video per bulan",
  "site.pricing.retention": "Proyek disimpan selama {days} hari",
  "site.pricing.featureWorkflows": "Semua workflow dan gaya teks",
  "site.pricing.featureVoice": "Perintah suara dan pembersihan AI",
  "site.pricing.choose": "Pilih {plan}",
  "site.pricing.current": "Paketmu saat ini",
  "site.pricing.manage": "Kelola langganan",
  "site.pricing.switch": "Ganti ke {plan}",
  "site.pricing.unavailable": "Belum tersedia",
  "site.pricing.redirecting": "Membuka checkout…",
  "site.pricing.checkoutFailed": "Checkout tidak bisa dibuka. Coba lagi sebentar lagi.",
  "site.pricing.loadFailed": "Paket tidak bisa dimuat. Coba lagi sebentar lagi.",
  "site.pricing.minutesHint":
    "Menit dihitung dari durasi video yang kamu unggah. Menit yang tidak terpakai tidak terbawa ke bulan berikutnya.",
  "site.pricing.vatNote":
    "Harga sudah termasuk PPN. Link (perusahaan Stripe) adalah Merchant of Record kami: Link yang menagihmu, mengurus PPN, dan mengirim fakturmu.",
  "site.pricing.testMode": "Mode tes — tanpa pembayaran sungguhan",
  "site.pricing.testersOnly": "Paket belum bisa dibeli — checkout masih dalam mode tes, khusus penguji undangan.",
  "site.pricing.betaTitle": "Gratis selama beta terbuka",
  "site.pricing.betaBody": "CleoCuts gratis selama masih beta. Paket berbayar dengan lebih banyak menit segera hadir.",

  "library.header.homeAria": "Editor CleoCuts",
  "library.header.title": "Perpustakaan",
  "library.header.newProject": "Proyek baru",

  "library.count.one": "{count} proyek",
  "library.count.other": "{count} proyek",
  "library.confirmDelete": "Hapus proyek ini secara permanen? Video dan semua editan akan dihapus dari server kami.",
  "library.deleteFailed": "Belum bisa dihapus. Coba lagi sebentar lagi.",

  "library.empty.title": "Perpustakaanmu masih kosong",
  "library.empty.body":
    "Setiap video yang kamu selesaikan akan muncul di sini. Kamu bisa unduh lagi, ambil teksnya, dan bagikan klip hook kapan pun.",
  "library.empty.cta": "Mulai proyek pertamamu",

  "library.card.playAria": "Putar pratinjau {name}",
  "library.card.noPreview": "tidak ada pratinjau",
  "library.card.customPreset": "Kustom",
  "library.card.deleteAria": "Hapus proyek",
  "library.card.expiresDays": "Terhapus otomatis dalam {n} hari",
  "library.card.expiresSoon": "Terhapus dalam 24 jam",
  "library.card.expired": "Kedaluwarsa — file sudah dihapus",
  "library.card.hooks.one": "{count} hook",
  "library.card.hooks.other": "{count} hook",
  "library.card.hookSeconds": "{seconds}dtk",
  "library.card.caption": "Caption",
  "library.card.copy": "salin",
  "library.card.copied": "disalin",

  "library.format.primary": "Edit utama",
  "library.format.hook": "Klip hook {n}",

  "library.time.justNow": "baru saja",
  "library.time.minutesAgo": "{n}m lalu",
  "library.time.hoursAgo": "{n}j lalu",
  "library.time.daysAgo": "{n}h lalu",

  "common.videoModal.closeAria": "Tutup pratinjau",
  "common.videoModal.close": "Tutup",
  "common.videoModal.dialogLabel": "Pratinjau video",

  /* ── Accounts (header, all pages) ── */
  "common.auth.signIn": "Masuk",
  "common.auth.account": "Akun",
  "common.auth.pricing": "Harga",
  "common.language": "Bahasa",
  "common.footer.legalAria": "Informasi hukum",
  "legal.onlyDeEn":
    "Halaman ini hanya tersedia dalam bahasa Jerman dan Inggris. Kamu sedang membaca versi bahasa Inggris.",
  "legal.termsKeyPoints":
    "Penting: dengan mengunggah, kamu menyatakan bahwa kamu berusia minimal 16 tahun serta memiliki hak atas videomu (bagian 3 dan 5).",
  "common.backHome": "Kembali ke beranda",
  "common.notFound.title": "Halaman tidak ditemukan",
  "common.notFound.body": "Halaman ini tidak ada atau sudah dipindahkan.",
  "common.error.title": "Terjadi kesalahan",
  "common.error.body": "Halaman ini tidak bisa ditampilkan. Coba lagi.",
  "common.error.retry": "Coba lagi",
  "common.error.ref": "Referensi error: {id}",
};
