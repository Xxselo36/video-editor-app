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

  "site.pricing.title": "간단한 요금제",
  "site.pricing.subtitle": "업로드하는 영상 길이(분)만큼 매월 결제하세요. 언제든 해지할 수 있어요.",
  "site.pricing.perMonth": "/ 월",
  "site.pricing.perYear": "/ 년",
  "site.pricing.priceAtCheckout": "결제 시 가격이 표시돼요",
  "site.pricing.popular": "가장 인기",
  "site.pricing.minutes": "매월 영상 {minutes}분",
  "site.pricing.retention": "프로젝트 {days}일 보관",
  "site.pricing.featureWorkflows": "모든 워크플로우와 자막 스타일",
  "site.pricing.featureVoice": "음성 명령과 AI 정리",
  "site.pricing.choose": "{plan} 선택",
  "site.pricing.current": "현재 요금제",
  "site.pricing.manage": "구독 관리",
  "site.pricing.switch": "{plan} 요금제로 변경",
  "site.pricing.unavailable": "아직 이용할 수 없어요",
  "site.pricing.redirecting": "결제 페이지를 여는 중…",
  "site.pricing.checkoutFailed": "결제 페이지를 열 수 없어요. 잠시 후 다시 시도해 주세요.",
  "site.pricing.loadFailed": "요금제를 불러올 수 없어요. 잠시 후 다시 시도해 주세요.",
  "site.pricing.minutesHint":
    "이용 시간은 업로드한 영상의 길이로 계산돼요. 사용하지 않은 시간은 다음 달로 이월되지 않아요.",
  "site.pricing.vatNote":
    "가격에는 부가세가 포함돼 있어요. 결제는 판매 대행사(Merchant of Record)인 Lemon Squeezy가 처리해요 — 요금 청구와 청구서 발송도 Lemon Squeezy가 맡아요.",
  "site.pricing.testMode": "테스트 모드 — 실제 결제 없음",
  "site.pricing.testersOnly": "아직 플랜을 구매할 수 없습니다. 결제가 테스트 모드이며 초대된 테스터만 이용할 수 있습니다.",
  "site.pricing.betaTitle": "오픈 베타 기간 무료",
  "site.pricing.betaBody": "베타 기간에는 CleoCuts를 무료로 쓸 수 있어요. 더 많은 이용 시간을 제공하는 유료 요금제가 곧 나와요.",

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
  "common.error.title": "문제가 발생했어요",
  "common.error.body": "이 페이지를 표시하지 못했어요. 다시 시도해 주세요.",
  "common.error.retry": "다시 시도",
  "common.error.ref": "오류 참조 번호: {id}",
};
