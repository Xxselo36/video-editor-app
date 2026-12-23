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

  "site.pricing.title": "機能はすべて込み。\n選ぶのは利用時間だけ。",
  "site.pricing.subtitle": "カウントされるのは、アップロードした動画の長さです（1本につき最低1分）。",
  "site.pricing.recommended": "おすすめ",
  "site.pricing.current": "現在のプラン",
  "site.pricing.unavailable": "近日公開",
  "site.pricing.minutes": "{minutes}分",
  "site.pricing.perMonth": "1か月あたり",
  "site.pricing.videos": "短い動画なら約{short}本、長い動画なら約{long}本",
  "site.pricing.videosKey": "短い動画：撮影3分。長い動画：撮影30分。",
  "site.pricing.continue": "{plan}で続ける",
  "site.pricing.note": "毎月解約できます。価格は付加価値税（VAT）込みです。",
  "site.pricing.every": "すべてのプランに共通",
  "site.pricing.exports": "動画1本につき3回まで書き出し",
  "site.pricing.exportsText": "その後も完成した動画はダウンロードできますが、もう一度書き出すことはできません。",
  "site.pricing.edit": "30日間編集できます",
  "site.pricing.editText": "完成した動画は、最後の書き出しから90日間残ります。",
  "site.pricing.length": "動画1本につき最長60分",
  "site.pricing.lengthText": "1080p・30fpsの場合です。それ以外は最長30分、容量は最大10GBです。",
  "site.pricing.all": "すべての字幕スタイルと音声コマンド",
  "site.pricing.allText": "書き出しは720pまたは1080pです。",
  "site.pricing.loadFailed": "プランを読み込めませんでした。少し時間をおいて、もう一度お試しください。",
  "site.pricing.testMode": "テストモード — 実際の請求は発生しません",
  "site.pricing.notStarted": "まだ公開前です。販売は始まっていません。",
  "site.pricing.betaTitle": "クローズドベータ",
  "site.pricing.betaBody": "購入できるプランはまだありません。",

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
  "common.accountDeleted.title": "アカウントを削除しました",
  "common.accountDeleted.body": "プロジェクトと動画も削除されます。数が多いと、あと数分かかります。自動で進みます。",
  "common.accountDeleted.plan": "プランは終了し、今後の請求はありません。確認のメールをお送りします。",
  "common.error.title": "問題が発生しました",
  "common.error.body": "このページを表示できませんでした。もう一度お試しください。",
  "common.error.retry": "再試行",
  "common.error.ref": "エラー参照番号: {id}",
};
