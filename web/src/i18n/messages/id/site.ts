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
  "site.pricing.title": "Semua sudah termasuk.\nKamu pilih menitnya.",
  "site.pricing.subtitle": "Yang dihitung adalah durasi video yang kamu unggah, minimal 1\u00a0menit per video.",
  "site.pricing.recommended": "Disarankan",
  "site.pricing.current": "Paketmu saat ini",
  "site.pricing.unavailable": "Belum tersedia",
  "site.pricing.minutes": "{minutes} menit",
  "site.pricing.perMonth": "per bulan",
  "site.pricing.videos": "sekitar {short} video pendek atau {long} video panjang",
  "site.pricing.videosKey": "Pendek: rekaman 3 menit. Panjang: rekaman 30 menit.",
  "site.pricing.continue": "Lanjut dengan {plan}",
  "site.pricing.note": "Bisa berhenti tiap bulan. Harga sudah termasuk PPN.",
  "site.pricing.every": "Di setiap paket",
  "site.pricing.exports": "3 ekspor per video",
  "site.pricing.exportsText": "Setelah itu video jadi masih bisa kamu unduh, tapi tidak bisa diekspor lagi.",
  "site.pricing.edit": "30 hari untuk mengedit",
  "site.pricing.editText": "Video jadi tersimpan 90 hari setelah ekspor terakhir.",
  "site.pricing.length": "Hingga 60 menit per video",
  "site.pricing.lengthText": "Dalam 1080p 30\u00a0fps. Selain itu hingga 30\u00a0menit. Maksimal 10\u00a0GB.",
  "site.pricing.all": "Semua gaya teks dan perintah suara",
  "site.pricing.allText": "Ekspor dalam 720p atau 1080p.",
  "site.pricing.loadFailed": "Paket tidak bisa dimuat. Coba lagi sebentar lagi.",
  "site.pricing.testMode": "Mode tes — tanpa pembayaran sungguhan",
  "site.pricing.notStarted": "Belum untuk umum: penjualan belum dimulai.",
  "site.pricing.betaTitle": "Beta tertutup",
  "site.pricing.betaBody": "Belum ada paket yang bisa dibeli.",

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
  "common.accountDeleted.title": "Akunmu sudah dihapus",
  "common.accountDeleted.body": "Proyek dan videomu juga. Kalau banyak, perlu beberapa menit lagi. Semuanya berjalan sendiri.",
  "common.accountDeleted.plan": "Paketmu sudah berakhir dan tidak ada tagihan lagi. Kamu akan menerima email tentang ini.",
  "common.error.title": "Terjadi kesalahan",
  "common.error.body": "Halaman ini tidak bisa ditampilkan. Coba lagi.",
  "common.error.retry": "Coba lagi",
  "common.error.ref": "Referensi error: {id}",
};
