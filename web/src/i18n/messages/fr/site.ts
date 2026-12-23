import type { SiteKey } from "../en";

export const frSite: Partial<Record<SiteKey, string>> = {
  /* ── Search and share: the landing's title and description ── */
  "site.meta.title": "CleoCuts : éditeur vidéo à commande vocale pour vidéos courtes",
  "site.meta.description":
    "Filme avec ton téléphone et parle à Cleo : dis « Cleo cut » après une prise ratée. CleoCuts retire les prises ratées, les pauses et les mots de remplissage, puis te rend une vidéo 9:16 sous-titrée.",

  // ── Landing: header ── //
  "site.header.homeAria": "Accueil CleoCuts",
  "site.header.openEditor": "Ouvrir l'éditeur",

  "site.footer.editor": "Éditeur",
  "site.footer.library": "Bibliothèque",
  "site.footer.imprint": "Mentions légales",
  "site.footer.privacy": "Confidentialité",
  "site.footer.terms": "Conditions d'utilisation",
  "site.footer.pricing": "Tarifs",

  // ── Pricing page ── //
  "site.pricing.title": "Tout est inclus.\nTu choisis les minutes.",
  "site.pricing.subtitle": "C’est la durée des vidéos que tu importes qui compte, au moins 1\u00a0minute par vidéo.",
  "site.pricing.recommended": "Recommandé",
  "site.pricing.current": "Ton offre actuelle",
  "site.pricing.unavailable": "Pas encore disponible",
  "site.pricing.minutes": "{minutes} minutes",
  "site.pricing.perMonth": "par mois",
  "site.pricing.videos": "environ {short} vidéos courtes ou {long} longues",
  "site.pricing.videosKey": "Courte\u00a0: 3 minutes filmées. Longue\u00a0: 30 minutes filmées.",
  "site.pricing.continue": "Continuer avec {plan}",
  "site.pricing.note": "Résiliable chaque mois. Prix TTC.",
  "site.pricing.every": "Dans chaque offre",
  "site.pricing.exports": "3 exports par vidéo",
  "site.pricing.exportsText": "Ensuite, tu peux toujours télécharger la vidéo finale, mais plus l’exporter à nouveau.",
  "site.pricing.edit": "30 jours pour modifier",
  "site.pricing.editText": "La vidéo finale reste disponible 90 jours après le dernier export.",
  "site.pricing.length": "Jusqu’à 60 minutes par vidéo",
  "site.pricing.lengthText": "En 1080p à 30\u00a0i/s. Tout le reste jusqu’à 30\u00a0minutes. 10\u00a0Go au maximum.",
  "site.pricing.all": "Tous les styles de sous-titres et les commandes vocales",
  "site.pricing.allText": "L’export se fait en 720p ou 1080p.",
  "site.pricing.loadFailed": "Impossible de charger les offres. Réessaie dans un instant.",
  "site.pricing.testMode": "Mode test — aucun paiement réel",
  "site.pricing.notStarted": "Pas encore public : la vente n’a pas commencé.",
  "site.pricing.betaTitle": "Bêta fermée",
  "site.pricing.betaBody": "Aucune offre n’est en vente pour l’instant.",

  // ── Library: header ── //
  "library.header.homeAria": "Éditeur CleoCuts",
  "library.header.title": "Bibliothèque",
  "library.header.newProject": "Nouveau projet",

  // ── Library: list ── //
  "library.count.one": "{count} projet",
  "library.count.other": "{count} projets",
  "library.confirmDelete": "Supprimer ce projet définitivement ? La vidéo et toutes les modifications sont effacées de nos serveurs.",
  "library.deleteFailed": "Suppression impossible pour le moment. Réessaie dans un instant.",

  // ── Library: empty state ── //
  "library.empty.title": "Ta bibliothèque est vide",
  "library.empty.body":
    "Chaque vidéo terminée apparaît ici. Tu peux la retélécharger, récupérer tes sous-titres et partager des extraits accrocheurs à tout moment.",
  "library.empty.cta": "Lance ton premier projet",

  // ── Library: project card ── //
  "library.card.playAria": "Lire l'aperçu de {name}",
  "library.card.noPreview": "pas d'aperçu",
  "library.card.customPreset": "Personnalisé",
  "library.card.deleteAria": "Supprimer le projet",
  "library.card.expiresDays": "Suppression automatique dans {n} jours",
  "library.card.expiresSoon": "Suppression dans moins de 24 heures",
  "library.card.expired": "Expiré — les fichiers ont été supprimés",
  "library.card.hooks.one": "{count} extrait accrocheur",
  "library.card.hooks.other": "{count} extraits accrocheurs",
  "library.card.hookSeconds": "{seconds}s",
  "library.card.caption": "Légende",
  "library.card.copy": "copier",
  "library.card.copied": "copié",

  // ── Library: download labels ── //
  "library.format.primary": "Montage principal",
  "library.format.hook": "Extrait accrocheur {n}",

  // ── Library: relative time ── //
  "library.time.justNow": "à l'instant",
  "library.time.minutesAgo": "il y a {n} min",
  "library.time.hoursAgo": "il y a {n} h",
  "library.time.daysAgo": "il y a {n} j",

  // ── Shared components ── //
  "common.videoModal.closeAria": "Fermer l'aperçu",
  "common.videoModal.close": "Fermer",
  "common.videoModal.dialogLabel": "Aperçu de la vidéo",
  "common.auth.signIn": "Se connecter",
  "common.auth.account": "Compte",
  "common.auth.pricing": "Tarifs",
  "common.language": "Langue",
  "common.footer.legalAria": "Informations légales",
  "legal.onlyDeEn":
    "Cette page n'est disponible qu'en allemand et en anglais. Tu lis la version anglaise.",
  "legal.termsKeyPoints":
    "Important\u00a0: en important une vidéo, tu confirmes avoir au moins 16 ans et détenir les droits sur ta vidéo (sections 3 et 5).",
  "common.backHome": "Retour à l'accueil",
  "common.notFound.title": "Page introuvable",
  "common.notFound.body": "Cette page n'existe pas ou a été déplacée.",
  "common.accountDeleted.title": "Ton compte est supprimé",
  "common.accountDeleted.body": "Tes projets et tes vidéos aussi. S’il y en a beaucoup, ça prend encore quelques minutes. Ça se fait tout seul.",
  "common.accountDeleted.plan": "Ton offre a pris fin, plus rien ne sera prélevé. Tu recevras un e\u2011mail à ce sujet.",
  "common.error.title": "Une erreur s'est produite",
  "common.error.body": "Impossible d'afficher cette page. Réessaie.",
  "common.error.retry": "Réessayer",
  "common.error.ref": "Référence de l'erreur : {id}",
};
