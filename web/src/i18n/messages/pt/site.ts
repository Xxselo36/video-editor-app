import type { SiteKey } from "../en";

export const ptSite: Partial<Record<SiteKey, string>> = {
  /* ── Search and share: the landing's title and description ── */
  "site.meta.title": "CleoCuts: editor de vídeo controlado por voz para vídeos curtos",
  "site.meta.description":
    "Grave com o celular e fale com a Cleo: diga “Cleo cut” depois de uma tomada ruim. A CleoCuts remove as tomadas ruins, as pausas e os vícios de linguagem e devolve um vídeo 9:16 com legendas.",

  // ── site: header ──
  "site.header.homeAria": "Início da CleoCuts",
  "site.header.openEditor": "Abrir editor",

  "site.footer.editor": "Editor",
  "site.footer.library": "Biblioteca",
  "site.footer.imprint": "Aviso legal",
  "site.footer.privacy": "Privacidade",
  "site.footer.terms": "Termos",
  "site.footer.pricing": "Preços",

  // ── site: pricing page ──
  "site.pricing.title": "Tudo incluído.\nVocê escolhe os minutos.",
  "site.pricing.subtitle": "Conta a duração dos vídeos que você envia, no mínimo 1\u00a0minuto por vídeo.",
  "site.pricing.recommended": "Recomendado",
  "site.pricing.current": "Seu plano atual",
  "site.pricing.unavailable": "Ainda não disponível",
  "site.pricing.minutes": "{minutes} minutos",
  "site.pricing.perMonth": "por mês",
  "site.pricing.videos": "cerca de {short} vídeos curtos ou {long} longos",
  "site.pricing.videosKey": "Curto: 3 minutos gravados. Longo: 30 minutos gravados.",
  "site.pricing.continue": "Continuar com {plan}",
  "site.pricing.note": "Cancele em qualquer mês. Preços com IVA incluído.",
  "site.pricing.every": "Em todos os planos",
  "site.pricing.exports": "3 exportações por vídeo",
  "site.pricing.exportsText": "Depois disso, você ainda pode baixar o vídeo final, mas não exportar de novo.",
  "site.pricing.edit": "30 dias para editar",
  "site.pricing.editText": "O vídeo final fica disponível por 90 dias após a última exportação.",
  "site.pricing.length": "Até 60 minutos por vídeo",
  "site.pricing.lengthText": "Em 1080p a 30\u00a0qps. Todo o resto, até 30\u00a0minutos. No máximo 10\u00a0GB.",
  "site.pricing.all": "Todos os estilos de legenda e comandos de voz",
  "site.pricing.allText": "A exportação sai em 720p ou 1080p.",
  "site.pricing.loadFailed": "Não foi possível carregar os planos. Tente novamente em um instante.",
  "site.pricing.testMode": "Modo de teste — sem pagamentos reais",
  "site.pricing.notStarted": "Ainda não é público: a venda ainda não começou.",
  "site.pricing.betaTitle": "Beta fechado",
  "site.pricing.betaBody": "Ainda não há planos à venda.",

  // ── library: header ──
  "library.header.homeAria": "Editor da CleoCuts",
  "library.header.title": "Biblioteca",
  "library.header.newProject": "Novo projeto",

  // ── library: list ──
  "library.count.one": "{count} projeto",
  "library.count.other": "{count} projetos",
  "library.confirmDelete": "Excluir este projeto permanentemente? O vídeo e todas as edições são removidos dos nossos servidores.",
  "library.deleteFailed": "Não foi possível excluir agora. Tente de novo em instantes.",

  // ── library: empty state ──
  "library.empty.title": "Sua biblioteca está vazia",
  "library.empty.body":
    "Todo vídeo que você finaliza aparece aqui. Você pode baixá-lo de novo, pegar suas legendas e compartilhar clipes de gancho a qualquer momento.",
  "library.empty.cta": "Comece seu primeiro projeto",

  // ── library: project card ──
  "library.card.playAria": "Reproduzir prévia de {name}",
  "library.card.noPreview": "sem prévia",
  "library.card.customPreset": "Personalizado",
  "library.card.deleteAria": "Excluir projeto",
  "library.card.expiresDays": "Excluído automaticamente em {n} dias",
  "library.card.expiresSoon": "Excluído em menos de 24 horas",
  "library.card.expired": "Expirado — os arquivos foram excluídos",
  "library.card.hooks.one": "{count} gancho",
  "library.card.hooks.other": "{count} ganchos",
  "library.card.hookSeconds": "{seconds}s",
  "library.card.caption": "Legenda",
  "library.card.copy": "copiar",
  "library.card.copied": "copiado",

  // ── library: download labels ──
  "library.format.primary": "Edição principal",
  "library.format.hook": "Clipe de gancho {n}",

  // ── library: relative time ──
  "library.time.justNow": "agora mesmo",
  "library.time.minutesAgo": "há {n}min",
  "library.time.hoursAgo": "há {n}h",
  "library.time.daysAgo": "há {n}d",

  // ── shared components ──
  "common.videoModal.closeAria": "Fechar prévia",
  "common.videoModal.close": "Fechar",
  "common.videoModal.dialogLabel": "Prévia do vídeo",
  "common.auth.signIn": "Entrar",
  "common.auth.account": "Conta",
  "common.auth.pricing": "Preços",

  "common.language": "Idioma",
  "common.footer.legalAria": "Informações legais",
  "legal.onlyDeEn":
    "Esta página só está disponível em alemão e inglês. Você está lendo a versão em inglês.",
  "legal.termsKeyPoints":
    "Importante: ao enviar um vídeo, você confirma que tem pelo menos 16 anos e os direitos sobre o seu vídeo (seções 3 e 5).",
  "common.backHome": "Voltar ao início",
  "common.notFound.title": "Página não encontrada",
  "common.notFound.body": "Esta página não existe ou foi movida.",
  "common.accountDeleted.title": "Sua conta foi excluída",
  "common.accountDeleted.body": "Seus projetos e vídeos também. Se forem muitos, leva mais alguns minutos. É automático.",
  "common.accountDeleted.plan": "Seu plano terminou e nada mais será cobrado. Você vai receber um e\u2011mail sobre isso.",
  "common.error.title": "Algo deu errado",
  "common.error.body": "Não foi possível mostrar esta página. Tente novamente.",
  "common.error.retry": "Tentar novamente",
  "common.error.ref": "Referência do erro: {id}",
};
