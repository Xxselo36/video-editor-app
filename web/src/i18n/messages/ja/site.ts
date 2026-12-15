import type { SiteKey } from "../en";

export const jaSite: Partial<Record<SiteKey, string>> = {
  /* ── Search and share: the landing's title and description ── */
  "site.meta.title": "CleoCuts：声で操作するショート動画エディタ",
  "site.meta.description":
    "スマホで撮りながらCleoに話しかけるだけ。失敗したテイクのあとに「Cleo cut」と言えば、CleoCutsが失敗テイク・間・フィラーをカットして、字幕付きの9:16動画に仕上げます。",

  // ── site.* (Landing) ─────────────────────────────────────────────────
  "site.header.homeAria": "CleoCuts ホーム",
  "site.header.openEditor": "エディタを開く",

  "site.footer.editor": "エディタ",
  "site.footer.library": "ライブラリ",
  "site.footer.imprint": "運営者情報",
  "site.footer.privacy": "プライバシー",
  "site.footer.terms": "利用規約",
  "site.footer.pricing": "料金",

  "site.pricing.title": "シンプルな料金プラン",
  "site.pricing.subtitle": "アップロードする動画の分数に応じた月額制。いつでも解約できます。",
  "site.pricing.perMonth": "/ 月",
  "site.pricing.perYear": "/ 年",
  "site.pricing.priceAtCheckout": "価格はお支払い画面で表示されます",
  "site.pricing.popular": "いちばん人気",
  "site.pricing.minutes": "毎月{minutes}分の動画",
  "site.pricing.retention": "プロジェクトを{days}日間保存",
  "site.pricing.featureWorkflows": "すべてのワークフローと字幕スタイル",
  "site.pricing.featureVoice": "音声コマンドとAIクリーンアップ",
  "site.pricing.choose": "{plan}を選ぶ",
  "site.pricing.current": "現在のプラン",
  "site.pricing.manage": "サブスクリプションを管理",
  "site.pricing.switch": "{plan}に切り替え",
  "site.pricing.unavailable": "近日公開",
  "site.pricing.redirecting": "お支払い画面を開いています…",
  "site.pricing.checkoutFailed": "お支払い画面を開けませんでした。少し時間をおいて、もう一度お試しください。",
  "site.pricing.loadFailed": "プランを読み込めませんでした。少し時間をおいて、もう一度お試しください。",
  "site.pricing.minutesHint":
    "分数はアップロードした動画の長さで計算されます。使わなかった分数は翌月に繰り越されません。",
  "site.pricing.vatNote":
    "価格はVAT(付加価値税)込みです。お支払いは、当社のMerchant of RecordであるLink(Stripeのグループ会社)が処理し、請求、VATの処理、請求書の発行を行います。",
  "site.pricing.testMode": "テストモード — 実際の請求は発生しません",
  "site.pricing.testersOnly": "プランはまだ購入できません。チェックアウトはテストモードで、招待されたテスターのみ利用できます。",
  "site.pricing.betaTitle": "オープンベータ期間中は無料",
  "site.pricing.betaBody": "ベータ期間中、CleoCutsは無料でご利用いただけます。より多くの分数を含む有料プランを近日公開予定です。",

  "library.header.homeAria": "CleoCuts エディタ",
  "library.header.title": "ライブラリ",
  "library.header.newProject": "新規プロジェクト",

  "library.count.one": "{count} 件のプロジェクト",
  "library.count.other": "{count} 件のプロジェクト",
  "library.confirmDelete": "このプロジェクトを完全に削除しますか?動画とすべての編集内容がサーバーから削除されます。",
  "library.deleteFailed": "今は削除できませんでした。少し待ってからもう一度お試しください。",

  "library.empty.title": "ライブラリは空です",
  "library.empty.body":
    "完成した動画はすべてここに表示されます。いつでも再ダウンロードしたり、字幕を取得したり、フッククリップを共有したりできます。",
  "library.empty.cta": "最初のプロジェクトを始める",

  "library.card.playAria": "{name} のプレビューを再生",
  "library.card.noPreview": "プレビューなし",
  "library.card.customPreset": "カスタム",
  "library.card.deleteAria": "プロジェクトを削除",
  "library.card.expiresDays": "{n}日後に自動削除",
  "library.card.expiresSoon": "24時間以内に削除されます",
  "library.card.expired": "期限切れ — ファイルは削除されました",
  "library.card.hooks.one": "{count} 件のフック",
  "library.card.hooks.other": "{count} 件のフック",
  "library.card.hookSeconds": "{seconds}秒",
  "library.card.caption": "キャプション",
  "library.card.copy": "コピー",
  "library.card.copied": "コピーしました",

  "library.format.primary": "メイン編集",
  "library.format.hook": "フッククリップ {n}",

  "library.time.justNow": "たった今",
  "library.time.minutesAgo": "{n}分前",
  "library.time.hoursAgo": "{n}時間前",
  "library.time.daysAgo": "{n}日前",

  "common.videoModal.closeAria": "プレビューを閉じる",
  "common.videoModal.close": "閉じる",
  "common.videoModal.dialogLabel": "動画のプレビュー",

  "common.auth.signIn": "サインイン",
  "common.auth.account": "アカウント",
  "common.auth.pricing": "料金",
  "common.language": "言語",
  "common.footer.legalAria": "法的情報",
  "legal.onlyDeEn": "このページはドイツ語と英語でのみ提供しています。英語版を表示しています。",
  "legal.termsKeyPoints":
    "重要：アップロードすると、16歳以上で動画の権利を持っていることを確認したことになります（第3条・第5条）。",
  "common.backHome": "ホームに戻る",
  "common.notFound.title": "ページが見つかりません",
  "common.notFound.body": "このページは存在しないか、移動した可能性があります。",
  "common.error.title": "問題が発生しました",
  "common.error.body": "このページを表示できませんでした。もう一度お試しください。",
  "common.error.retry": "再試行",
  "common.error.ref": "エラー参照番号: {id}",
};
