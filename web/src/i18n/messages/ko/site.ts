import type { SiteKey } from "../en";

export const koSite: Partial<Record<SiteKey, string>> = {
  /* ── Search and share: the landing's title and description ── */
  "site.meta.title": "CleoCuts: 음성으로 조작하는 숏폼 동영상 편집기",
  "site.meta.description":
    "휴대폰으로 찍으면서 Cleo에게 말하세요. 실패한 촬영분 뒤에 “Cleo cut”이라고 말하면 CleoCuts가 실패한 촬영분, 멈춤, 군말을 지우고 자막이 들어간 9:16 동영상을 돌려줘요.",

  // ── site.* (Landing) ─────────────────────────────────────────────────
  "site.header.homeAria": "CleoCuts 홈",
  "site.header.openEditor": "편집기 열기",

  "site.footer.editor": "편집기",
  "site.footer.library": "라이브러리",
  "site.footer.imprint": "사업자 정보",
  "site.footer.privacy": "개인정보 보호",
  "site.footer.terms": "이용약관",
  "site.footer.pricing": "요금제",

  "site.pricing.title": "모든 기능 포함.\n이용 시간만 고르세요.",
  "site.pricing.subtitle": "업로드한 동영상의 길이만큼 차감돼요(영상당 최소 1분).",
  "site.pricing.recommended": "추천",
  "site.pricing.current": "현재 요금제",
  "site.pricing.unavailable": "아직 이용할 수 없어요",
  "site.pricing.minutes": "{minutes}분",
  "site.pricing.perMonth": "매월",
  "site.pricing.videos": "짧은 영상 약 {short}개 또는 긴 영상 약 {long}개",
  "site.pricing.videosKey": "짧은 영상: 촬영 3분. 긴 영상: 촬영 30분.",
  "site.pricing.continue": "{plan} 요금제로 계속하기",
  "site.pricing.note": "매월 해지할 수 있어요. 가격에는 부가세(VAT)가 포함돼 있어요.",
  "site.pricing.every": "모든 요금제에 포함",
  "site.pricing.exports": "영상마다 3번 내보내기",
  "site.pricing.exportsText": "그 뒤에도 완성된 영상은 다운로드할 수 있지만, 다시 내보낼 수는 없어요.",
  "site.pricing.edit": "30일 동안 편집 가능",
  "site.pricing.editText": "완성된 영상은 마지막 내보내기 후 90일 동안 보관돼요.",
  "site.pricing.length": "영상당 최대 60분",
  "site.pricing.lengthText": "1080p 30fps 기준이에요. 그 외에는 최대 30분, 용량은 최대 10GB예요.",
  "site.pricing.all": "모든 자막 스타일과 음성 명령",
  "site.pricing.allText": "720p 또는 1080p로 내보내요.",
  "site.pricing.loadFailed": "요금제를 불러올 수 없어요. 잠시 후 다시 시도해 주세요.",
  "site.pricing.testMode": "테스트 모드 — 실제 결제 없음",
  "site.pricing.notStarted": "아직 공개 전입니다. 판매가 시작되지 않았습니다.",
  "site.pricing.betaTitle": "비공개 베타",
  "site.pricing.betaBody": "아직 구매할 수 있는 요금제가 없어요.",

  "library.header.homeAria": "CleoCuts 편집기",
  "library.header.title": "라이브러리",
  "library.header.newProject": "새 프로젝트",

  "library.count.one": "프로젝트 {count}개",
  "library.count.other": "프로젝트 {count}개",
  "library.confirmDelete": "이 프로젝트를 영구 삭제할까요? 영상과 모든 편집 내용이 서버에서 삭제돼요.",
  "library.deleteFailed": "지금은 삭제할 수 없어요. 잠시 후 다시 시도해 주세요.",

  "library.empty.title": "라이브러리가 비어 있어요",
  "library.empty.body":
    "완료한 영상은 모두 여기에 표시돼요. 언제든 다시 다운로드하고, 캡션을 가져오고, 하이라이트 클립을 공유할 수 있어요.",
  "library.empty.cta": "첫 프로젝트 시작하기",

  "library.card.playAria": "{name} 미리보기 재생",
  "library.card.noPreview": "미리보기 없음",
  "library.card.customPreset": "커스텀",
  "library.card.deleteAria": "프로젝트 삭제",
  "library.card.expiresDays": "{n}일 후 자동 삭제",
  "library.card.expiresSoon": "24시간 이내에 삭제돼요",
  "library.card.expired": "만료됨 — 파일이 삭제되었어요",
  "library.card.hooks.one": "하이라이트 {count}개",
  "library.card.hooks.other": "하이라이트 {count}개",
  "library.card.hookSeconds": "{seconds}초",
  "library.card.caption": "캡션",
  "library.card.copy": "복사",
  "library.card.copied": "복사됨",

  "library.format.primary": "메인 편집본",
  "library.format.hook": "하이라이트 클립 {n}",

  "library.time.justNow": "방금 전",
  "library.time.minutesAgo": "{n}분 전",
  "library.time.hoursAgo": "{n}시간 전",
  "library.time.daysAgo": "{n}일 전",

  "common.videoModal.closeAria": "미리보기 닫기",
  "common.videoModal.close": "닫기",
  "common.videoModal.dialogLabel": "영상 미리보기",

  "common.auth.signIn": "로그인",
  "common.auth.account": "계정",
  "common.auth.pricing": "요금제",
  "common.language": "언어",
  "common.footer.legalAria": "법적 고지",
  "legal.onlyDeEn": "이 페이지는 독일어와 영어로만 제공돼요. 지금은 영어 버전을 보고 있어요.",
  "legal.termsKeyPoints":
    "중요: 업로드하면 만 16세 이상이며 동영상에 대한 권리가 있음을 확인하는 것으로 간주돼요(제3조, 제5조).",
  "common.backHome": "홈으로 돌아가기",
  "common.notFound.title": "페이지를 찾을 수 없어요",
  "common.notFound.body": "이 페이지는 없거나 다른 곳으로 옮겨졌어요.",
  "common.accountDeleted.title": "계정이 삭제됐어요",
  "common.accountDeleted.body": "프로젝트와 동영상도 삭제돼요. 많으면 몇 분 더 걸려요. 저절로 진행돼요.",
  "common.accountDeleted.plan": "요금제가 끝났고 더는 결제되지 않아요. 이메일로도 알려 드려요.",
  "common.error.title": "문제가 발생했어요",
  "common.error.body": "이 페이지를 표시하지 못했어요. 다시 시도해 주세요.",
  "common.error.retry": "다시 시도",
  "common.error.ref": "오류 참조 번호: {id}",
};
