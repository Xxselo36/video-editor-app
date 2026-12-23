import type { SiteKey } from "../en";

export const esSite: Partial<Record<SiteKey, string>> = {
  /* ── Search and share: the landing's title and description ── */
  "site.meta.title": "CleoCuts: editor de video controlado por voz para videos cortos",
  "site.meta.description":
    "Graba con tu teléfono y habla con Cleo: di «Cleo cut» después de una toma fallida. CleoCuts quita las tomas fallidas, las pausas y las muletillas, y te devuelve un video 9:16 con subtítulos.",

  /* ── Landing: header ── */
  "site.header.homeAria": "Inicio de CleoCuts",
  "site.header.openEditor": "Abrir editor",

  "site.footer.editor": "Editor",
  "site.footer.library": "Biblioteca",
  "site.footer.imprint": "Aviso legal",
  "site.footer.privacy": "Privacidad",
  "site.footer.terms": "Términos",
  "site.footer.pricing": "Precios",

  /* ── Pricing page ── */
  "site.pricing.title": "Todo incluido.\nTú eliges los minutos.",
  "site.pricing.subtitle": "Cuenta la duración de los videos que subes, como mínimo 1\u00a0minuto por video.",
  "site.pricing.recommended": "Recomendado",
  "site.pricing.current": "Tu plan actual",
  "site.pricing.unavailable": "Aún no disponible",
  "site.pricing.minutes": "{minutes} minutos",
  "site.pricing.perMonth": "al mes",
  "site.pricing.videos": "unos {short} videos cortos o {long} largos",
  "site.pricing.videosKey": "Corto: 3 minutos grabados. Largo: 30 minutos grabados.",
  "site.pricing.continue": "Continuar con {plan}",
  "site.pricing.note": "Cancela cualquier mes. Precios con IVA incluido.",
  "site.pricing.every": "En todos los planes",
  "site.pricing.exports": "3 exportaciones por video",
  "site.pricing.exportsText": "Después puedes seguir descargando el video terminado, pero no exportarlo de nuevo.",
  "site.pricing.edit": "30 días para editar",
  "site.pricing.editText": "El video terminado se conserva 90 días después de la última exportación.",
  "site.pricing.length": "Hasta 60 minutos por video",
  "site.pricing.lengthText": "En 1080p a 30\u00a0fps. Todo lo demás, hasta 30\u00a0minutos. Máximo 10\u00a0GB.",
  "site.pricing.all": "Todos los estilos de subtítulos y comandos de voz",
  "site.pricing.allText": "Se exporta en 720p o 1080p.",
  "site.pricing.loadFailed": "No pudimos cargar los planes. Inténtalo de nuevo en un momento.",
  "site.pricing.testMode": "Modo de prueba — sin pagos reales",
  "site.pricing.notStarted": "Aún no es público: la venta todavía no ha empezado.",
  "site.pricing.betaTitle": "Beta cerrada",
  "site.pricing.betaBody": "Todavía no hay planes a la venta.",

  /* ── Library: header ── */
  "library.header.homeAria": "Editor de CleoCuts",
  "library.header.title": "Biblioteca",
  "library.header.newProject": "Nuevo proyecto",

  /* ── Library: list ── */
  "library.count.one": "{count} proyecto",
  "library.count.other": "{count} proyectos",
  "library.confirmDelete": "¿Eliminar este proyecto para siempre? El vídeo y todas las ediciones se borran de nuestros servidores.",
  "library.deleteFailed": "No se pudo eliminar ahora. Inténtalo de nuevo en un momento.",

  /* ── Library: empty state ── */
  "library.empty.title": "Tu biblioteca está vacía",
  "library.empty.body":
    "Cada video que termines aparecerá aquí. Puedes volver a descargarlo, copiar tus subtítulos y compartir clips gancho en cualquier momento.",
  "library.empty.cta": "Empieza tu primer proyecto",

  /* ── Library: project card ── */
  "library.card.playAria": "Reproducir vista previa de {name}",
  "library.card.noPreview": "sin vista previa",
  "library.card.customPreset": "Personalizado",
  "library.card.deleteAria": "Eliminar proyecto",
  "library.card.expiresDays": "Se elimina automáticamente en {n} días",
  "library.card.expiresSoon": "Se elimina en menos de 24 horas",
  "library.card.expired": "Caducado: los archivos se eliminaron",
  "library.card.hooks.one": "{count} gancho",
  "library.card.hooks.other": "{count} ganchos",
  "library.card.hookSeconds": "{seconds}s",
  "library.card.caption": "Descripción",
  "library.card.copy": "copiar",
  "library.card.copied": "copiado",

  /* ── Library: download labels ── */
  "library.format.primary": "Edición principal",
  "library.format.hook": "Clip gancho {n}",

  /* ── Library: relative time ── */
  "library.time.justNow": "justo ahora",
  "library.time.minutesAgo": "hace {n} min",
  "library.time.hoursAgo": "hace {n} h",
  "library.time.daysAgo": "hace {n} d",

  /* ── Shared components ── */
  "common.videoModal.closeAria": "Cerrar vista previa",
  "common.videoModal.close": "Cerrar",
  "common.videoModal.dialogLabel": "Vista previa del video",

  /* ── Accounts (header, all pages) ── */
  "common.auth.signIn": "Iniciar sesión",
  "common.auth.account": "Cuenta",
  "common.auth.pricing": "Precios",
  "common.language": "Idioma",
  "common.footer.legalAria": "Información legal",
  "legal.onlyDeEn":
    "Esta página solo está disponible en alemán e inglés. Estás leyendo la versión en inglés.",
  "legal.termsKeyPoints":
    "Importante: al subir un video, confirmas que tienes al menos 16 años y los derechos sobre tu video (secciones 3 y 5).",
  "common.backHome": "Volver al inicio",
  "common.notFound.title": "Página no encontrada",
  "common.notFound.body": "Esta página no existe o se ha movido.",
  "common.accountDeleted.title": "Tu cuenta está eliminada",
  "common.accountDeleted.body": "Tus proyectos y videos también. Si son muchos, tarda unos minutos más. Se hace solo.",
  "common.accountDeleted.plan": "Tu plan terminó y no se te cobrará nada más. Recibirás un correo sobre esto.",
  "common.error.title": "Algo salió mal",
  "common.error.body": "No se pudo mostrar esta página. Inténtalo de nuevo.",
  "common.error.retry": "Intentar de nuevo",
  "common.error.ref": "Referencia del error: {id}",
};
