/**
 * English strings for the /app screens outside the editor (web/src/app/app,
 * web/src/features; the editor's are in ./editor.ts).
 * Flat keys, grouped by screen. "{name}" = placeholder filled at runtime.
 * Plurals use separate …One / …Other keys.
 */
export const enApp = {
  // ── Header ──────────────────────────────────────────────────────────
  "app.header.homeAria": "CleoCuts home",
  "app.header.library": "Library",
  "app.header.beta": "Beta",
  "app.header.opening": "Opening…",

  // ── App shell: the menu (tab bar on phones, sidebar from 960 px) ─────
  "app.nav.label": "Main menu",
  "app.nav.upload": "Upload",
  "app.nav.uploadVideo": "Upload video",
  "app.nav.settings": "Settings",
  "app.nav.skip": "Skip to content",

  // ── Einstellungen (/app/settings) ─────────────────────────────────
  "app.settings.appLanguage": "App language",
  "app.settings.manageAccount": "Account & plan",
  "app.settings.voice": "Voice commands",
  "app.settings.voiceTry": "Try “Cleo cut”",
  "app.settings.legal": "Legal",
  "app.settings.beta": "You're using the CleoCuts beta.",
  "app.settings.closedBeta": "CleoCuts is a closed beta right now.",
  "app.settings.cmd": "“{cmd}”",
  "app.settings.help": "Help",
  "app.settings.tour": "Show the editor tour again",
  "app.settings.tourSub": "A short walk through the editor",
  "app.settings.tourArmed": "It starts the next time you open a project in the editor.",
  "app.settings.tourBlocked": "Not possible here: this browser doesn't let CleoCuts save anything.",
  "app.settings.feedback": "Send feedback",
  "app.settings.feedbackSubject": "Feedback on CleoCuts",
  "app.settings.feedbackContext": "App language: {lang} · Page: {page}",
  "app.settings.install": "App on your phone",
  "app.settings.install.lead": "Put CleoCuts on your phone as an app.",
  "app.settings.install.leadSub": "It then opens like an app, without the browser bars.",
  "app.settings.install.iosShare": "Tap “Share” {share}. Don't see it? Tap the three dots {more} first.",
  "app.settings.install.ipadShare": "Tap “Share” {share}, then “More”.",
  "app.settings.install.iosAdd": "Scroll down and tap “Add to Home Screen” {add}. Not there? Tap “Edit Actions” at the end and add it.",
  "app.settings.install.iosConfirm": "If you see “Open as Web App”, leave it on. Then tap “Add”.",
  "app.settings.install.iosNote": "The app on your Home Screen keeps its own list: projects from this browser don't show up there.",
  "app.settings.install.iosNoteAccount": "In the app on your Home Screen, sign in once more: your projects are there too.",
  "app.settings.install.button": "Install app",
  "app.settings.install.menu": "Open the browser menu {menu} and tap “Install and create shortcut” (older versions: “Add to Home screen”), then “Install”.",
  "app.settings.install.inApp": "Open this page in {browser} first: the browser inside this app can't do this.",
  "app.settings.install.done": "Installed: CleoCuts is on your home screen now.",
  "app.settings.data": "Your data",
  "app.settings.data.browser": "Only in this browser",
  "app.settings.data.browserSub": "Only this browser remembers your projects. Clear its site data and the list is gone; Safari can also clear it after a week without a visit. The projects themselves stay until they're deleted automatically.",
  "app.settings.data.account": "In your account",
  "app.settings.data.accountSub": "Your projects are kept in your account. You see them on every device you're signed in on.",
  "app.settings.data.retention": "Deleted after {days} days",
  "app.settings.data.retentionSub": "A project that isn't changed for {days} days is deleted automatically, videos included. Every change starts the {days} days again.",
  // The same with the storage rule: two rows, their days from GET /config.
  "app.settings.data.edit": "{days} days to edit",
  "app.settings.data.editSub": "From the upload. Then we delete the recording and everything you haven't exported.",
  "app.settings.data.videos": "Finished videos: {days} days",
  "app.settings.data.videosSub": "From the last export. Until then you can download them.",
  "app.settings.deleteAll": "Delete all my projects",
  "app.settings.deleteAll.none": "No projects to delete.",
  "app.settings.deleteAll.done": "All projects deleted.",
  "app.settings.deleteAll.title": "Delete all projects?",
  "app.settings.deleteAll.bodyOne": "{count} project and its videos will be deleted, here and on our servers. This can't be undone.",
  "app.settings.deleteAll.bodyOther": "{count} projects and their videos will be deleted, here and on our servers. This can't be undone.",
  "app.settings.deleteAll.bodyBrowserOne": "{count} project in this browser and its videos will be deleted, here and on our servers. Projects in other browsers stay. This can't be undone.",
  "app.settings.deleteAll.bodyBrowserOther": "{count} projects in this browser and their videos will be deleted, here and on our servers. Projects in other browsers stay. This can't be undone.",
  "app.settings.deleteAll.confirm": "Delete all",
  "app.settings.deleteAll.running": "Deleting… {done} of {total}",
  "app.settings.deleteAll.failedOne": "{failed} of {total} couldn't be deleted. Try again in a moment.",
  "app.settings.deleteAll.failedOther": "{failed} of {total} couldn't be deleted. Try again in a moment.",
  "app.settings.deleteAll.elsewhere": "An upload is still running in another tab: cancel it there first.",
  "app.settings.deleteAll.notNow": "Couldn't reach CleoCuts right now. Nothing was deleted. Try again in a moment.",

  // ── Browser notifications ───────────────────────────────────────────
  "app.notify.readyTitle": "CleoCuts — your video is ready",

  // ── Toasts / notices ────────────────────────────────────────────────
  "app.notice.loadFailed": "Couldn't load the project right now. Please try again in a moment.",
  "app.notice.alreadyExporting": "This video is already being exported. Its card shows the progress.",
  "app.notice.offline": "Can't reach the server. Check your internet and try again.",

  // ── Errors ──────────────────────────────────────────────────────────
  "app.errors.expired":
    "This project no longer exists on the server (expired or server update). Please upload the video again.",
  "app.errors.generic": "Something went wrong. Please try again.",
  "app.errors.busy": "This video is still being processed. Please wait until it's done.",
  "app.errors.notEditable": "This project can't be edited any more. Please upload the video again.",
  "app.errors.connection": "The connection dropped. Check your internet and try again.",
  "app.errors.interrupted":
    "The upload was interrupted (page reloaded or app switched). Please upload the video again.",
  // The picked file was deleted, moved or its drive pulled out during the upload; beside "Choose the same video"
  "app.errors.fileGone": "We can't get at the file any more. Choose the same video again to continue.",
  "app.errors.tooLarge": "The file is too large. Please trim the video or export it smaller.",
  "app.errors.noSpeech": "We couldn't find any speech in this video. CleoCuts cuts and captions videos where someone talks. Try a clip with a voice.",
  "app.errors.noSpeechRefunded": "We couldn't find any speech in this video. CleoCuts cuts and captions videos where someone talks. Try a clip with a voice. The minutes were credited back.",
  "app.errors.noAudioTrack": "This video has no sound track, so there's nothing to cut or caption. Nothing was charged.",
  "app.errors.renderFailed":
    "Rendering failed. Your edits are saved — open the project and render again.",
  "app.errors.serverNoResponse": "Server did not respond. Please try again.",
  "app.errors.serverBusy": "Our servers are busy right now. Please try again in a few minutes.",
  "app.errors.serverStorageFull": "This video is too large for our servers right now. Try again in a few minutes or shorten it.",
  "app.errors.tooManyUploads": "Too many uploads in a short time. Wait a few minutes.",
  "app.errors.saveEditsFailed": "Couldn't save your edits — check your connection and try again.",
  "app.errors.title": "Something went wrong",
  "app.errors.tryAgain": "Try again",
  // Accounts + billing (only reachable when they are switched on)
  "app.errors.signInRequired": "Your session has ended. Please sign in again and retry.",
  "app.errors.subscriptionRequired": "Uploading needs a plan. Please choose one on the pricing page.",
  "app.errors.quotaExceeded": "You don't have enough minutes left for this video.",
  "app.errors.unreadableVideo":
    "We couldn't read this video file. Please export it again as MP4 or MOV and upload it.",
  // Upload limits (413 / 429 from the backend, also checked before uploading).
  // …Max: only the limit is known (a job's failure). {light}: minutes in 1080p at 30 fps
  "app.errors.fileTooLarge": "This video is {size}\u00a0GB. The limit is {max}\u00a0GB. Shorten it or export it smaller.",
  "app.errors.fileTooLargeHint": "In 1080p at 30\u00a0fps a whole hour fits.",
  "app.errors.fileTooLargeMax":
    "This file is larger than {max}\u00a0GB. Please trim the video or export it smaller.",
  "app.errors.videoTooLong": "This video is {length}\u00a0min long. Up to {light}\u00a0min only works in 1080p at 30\u00a0fps, otherwise up to\u00a0{max}. Shorten or split it.",
  "app.errors.videoTooLongLight": "This video is {length}\u00a0min long. The limit is\u00a0{max}. Shorten or split it.",
  "app.errors.videoTooLongMax":
    "This video is longer than {max}\u00a0minutes. Please trim it or split it into parts.",
  "app.errors.tooManyJobs":
    "You already have the maximum number of videos processing. Please wait until one is ready, then try again.",

  // ── Accounts ────────────────────────────────────────────────────────
  "app.auth.signInToContinue": "Sign in to open your projects.",
  "app.auth.loadFailed":
    "Couldn't load sign-in. Check your connection (or allow this site in your content blocker) and try again.",
  // The closed beta: above the sign-in form, and /app/new of an account
  // that isn't approved
  "app.auth.closedBetaTitle": "Closed beta.",
  "app.auth.closedBeta": "{title} Uploading only works with an approved email address. Sign in with that address.",
  "app.access.title": "This account isn't in the beta",
  "app.access.body": "CleoCuts is a closed beta right now. Only approved email addresses can upload videos.",
  "app.access.signedIn": "Signed in",
  "app.access.otherEmail": "Approved with a different address?",
  "app.access.switch": "Sign in with another email",

  // ── Billing: upload blocked (402) + minutes left ────────────────────
  "app.paywall.subscriptionTitle": "Choose a plan to upload",
  "app.paywall.subscriptionBody":
    "Uploads need an active plan. Pick one — it only takes a minute, and you can cancel any time.",
  "app.paywall.quotaTitle": "Not enough minutes left",
  "app.paywall.quotaBody": "You have {left} min left this period — this video needs {needed} min.",
  "app.paywall.quotaBodyUnknown": "This video is longer than the minutes you have left this period.",
  "app.paywall.seePlans": "See plans",
  "app.paywall.close": "Not now",
  "app.billing.minutesLeft": "{n} min left this period",
  "app.billing.betaMinutesLeft": "{left} of {total} beta minutes left",
  "app.billing.choosePlan": "Choose a plan to upload",

  // ── Account page (/app/account) ─────────────────────────────────────
  "app.account.title": "Account",
  "app.account.signedInAs": "Signed in as {email}",
  "app.account.plan": "Plan",
  "app.account.noPlan": "No plan yet",
  "app.account.owner": "Full access, no minute limit",
  "app.account.betaAccess": "Beta access",
  "app.account.betaMonthly": "{n}\u00a0min every month",
  "app.account.betaUntil": "Until {date}",
  "app.account.betaNext": "New minutes on {date}",
  "app.account.betaNote": "What counts is the length of the videos you upload. Editing and exporting cost no minutes.",
  // … with a least charge per video, {min}: "1 minute"; then how often a video can be exported.
  "app.account.betaNoteMin": "What counts is the length of the videos you upload, at least {min} per video. Editing and exporting cost no minutes.",
  "app.account.betaNoteExports": "You can export each video {n} times.",
  "app.account.status.active": "{price} per month · next payment on {date}",
  "app.account.status.next": "From {date}: {plan}, {price} per month",
  "app.account.undoChange": "Take back the change",
  "app.account.status.cancelled": "Ends on {date}",
  "app.account.status.pastDue": "Payment past due — please update your payment method.",
  "app.account.status.comp": "Complimentary",
  "app.account.usage": "Minutes this period",
  "app.account.usageOf": "{used} of {limit} min used",
  "app.account.minutes": "Your minutes",
  "app.account.nextMinutes": "New minutes on {date}: {minutes}",
  "app.account.minutesUntil": "Your minutes are valid until {date}.",
  "app.account.manage": "Manage subscription",
  "app.account.manageHint": "Invoices and payment method: under “Manage subscription”.",
  "app.account.manageHintCancelled": "Undo the cancellation, invoices, payment method: under “Manage subscription”.",
  "app.account.changePlan": "Change plan",
  "app.account.choosePlan": "Choose a plan",
  "app.account.portalFailed": "Couldn't open the billing portal. Please try again in a moment.",
  "app.account.loadFailed": "Couldn't load your account right now. Please try again in a moment.",
  "app.account.testMode": "Test mode",

  // ── Library fallbacks ───────────────────────────────────────────────
  "app.library.untitled": "Untitled",

  // ── Workflow presets ────────────────────────────────────────────────
  "app.preset.tiktok.label": "TikTok / Reels",
  "app.preset.tiktok.tagline": "Vertical short-form",
  "app.preset.tiktok.desc": "Voice-triggers, Clipper captions, auto-vertical crop",
  "app.preset.tiktok.bullet1": "Voice-triggers on: say “Cleo cut” to redo",
  "app.preset.tiktok.bullet2": "Bold Clipper-style captions",
  "app.preset.tiktok.bullet3": "Auto vertical 9:16 with face tracking",
  "app.preset.podcast.label": "Podcast Long-Form",
  "app.preset.podcast.tagline": "Full episode + clips",
  "app.preset.podcast.desc": "AI cleanup, hook detection, multi-format export",
  "app.preset.podcast.bullet1": "AI cleanup on your transcript",
  "app.preset.podcast.bullet2": "3 hook clips picked automatically",
  "app.preset.podcast.bullet3": "Full episode + 9:16 clips exported",
  "app.preset.vlog.label": "Vlog Cleanup",
  "app.preset.vlog.tagline": "Solo talking-head",
  "app.preset.vlog.desc": "Remove fillers, subtle captions, keep aspect",
  "app.preset.vlog.bullet1": "Removes “ähm”, “uh”, long pauses",
  "app.preset.vlog.bullet2": "Subtle captions that don't distract",
  "app.preset.vlog.bullet3": "Keeps your original aspect",
  "app.preset.captions.label": "Just Captions",
  "app.preset.captions.tagline": "Add captions only",
  "app.preset.captions.desc": "Burn captions on your video — no cuts, no cleanup",
  "app.preset.captions.bullet1": "Burns captions in your picked style",
  "app.preset.captions.bullet2": "No cuts, no cleanup",
  "app.preset.captions.bullet3": "Fastest — just captions",
  "app.preset.custom.label": "Custom",
  "app.preset.custom.tagline": "Configure everything",
  "app.preset.custom.desc": "Full settings — pick every knob yourself",
  "app.preset.custom.bullet1": "Every setting exposed",
  "app.preset.custom.bullet2": "Pick captions, cuts, format yourself",
  "app.preset.custom.bullet3": "For when you know what you want",

  // ── Caption styles ──────────────────────────────────────────────────
  "app.captions.clean": "Clean",
  "app.captions.classic": "Classic",
  "app.captions.clipper": "Clipper",
  "app.captions.highlight": "Highlight",
  "app.captions.flash": "Flash",
  "app.captions.punch": "Punch",
  "app.captions.elegant": "Elegant",
  "app.captions.subtle": "Subtle",
  "app.captions.none": "No captions",

  // ── Cut styles ──────────────────────────────────────────────────────
  "app.cutStyle.tight.label": "Tight",
  "app.cutStyle.tight.desc": "Aggressive",
  "app.cutStyle.balanced.label": "Balanced",
  "app.cutStyle.balanced.desc": "Default",
  "app.cutStyle.smooth.label": "Smooth",
  "app.cutStyle.smooth.desc": "Keep pauses",

  // ── Export formats ──────────────────────────────────────────────────
  "app.format.9x16.desc": "TikTok / Reels / Shorts",
  "app.format.1x1.desc": "Instagram feed",
  "app.format.16x9.desc": "YouTube / desktop",

  // ── Dashboard ───────────────────────────────────────────────────────
  "app.dashboard.workspace": "Your workspace",
  "app.dashboard.inProgressCountOne": "{count} video in progress",
  "app.dashboard.inProgressCountOther": "{count} videos in progress",
  "app.dashboard.readyCountOne": "{count} video ready to review",
  "app.dashboard.readyCountOther": "{count} videos ready to review",
  "app.dashboard.failedCountOne": "{count} video failed",
  "app.dashboard.failedCountOther": "{count} videos failed",
  "app.dashboard.readyWhenYouAre": "Ready when you are",
  "app.dashboard.newVideo": "New video",
  "app.dashboard.inProgress": "In progress",
  "app.dashboard.recentProjects": "Recent projects",
  "app.dashboard.viewAll": "View all",
  "app.dashboard.startFirst": "Start your first video",
  "app.dashboard.startFirstSub": "Pick a workflow — CleoCuts handles captions, format, cleanup",
  "app.dashboard.voiceTeaser": "Say “Cleo” while recording — save hours of editing",

  // ── Workflow picker ─────────────────────────────────────────────────
  "app.picker.backToDashboard": "Back to dashboard",

  // ── Start screen (/app/new, UX6) ────────────────────────────────────
  "app.start.title": "New video",
  "app.start.drop": "or drop it here",
  "app.start.choose": "Choose video",
  // The length limit, the one caption under "Choose video" (features/start/PickScreen;
  // formats and the size cap aren't listed: a file over a limit is refused with it)
  "app.start.maxLength": "up to {minutes}\u00a0min",
  // Where a video in 1080p at 30 fps may be longer than any other: both limits instead
  "app.start.maxLengthLight": "1080p at 30\u00a0fps: up to {minutes}\u00a0min",
  "app.start.maxLengthOther": "otherwise up to {minutes}\u00a0min",
  // The filming tip above the card, once per device (features/start/FilmTip). {light}, {max}: minutes; the short
  // text where one limit holds for all. The path: Apple's own names in this language, a chevron between its steps;
  // on a computer "iPhone:" stands before it
  "app.start.tip.title": "Film in 1080p at 30\u00a0fps",
  "app.start.tip.text": "Your video uploads much faster and can be {light}\u00a0minutes long instead of {max}. Exports are 1080p at most.",
  "app.start.tip.textShort": "Your video uploads much faster. Exports are 1080p at most.",
  "app.start.tip.path": "Settings › Camera › Record Video › 1080p at 30\u00a0fps",
  "app.start.tip.iphone": "iPhone:",
  "app.start.tip.ok": "Got it",
  "app.start.preparing": "Preparing video…",
  "app.start.iosHint": "Long videos are prepared on your iPhone or iPad before they upload. For a 10-minute video this can take a minute or more.",
  "app.start.preparingSlow": "Still preparing the video. Please wait and keep this page open.",
  // The picked file is still on its way to this device: under "Preparing video…", the second sentence only there; and under the upload's bar
  "app.start.fileLoading": "The file is still loading, from iCloud for example.",
  "app.start.fileLoadingOther": "You can also choose another video.",
  // iOS gave up on a very large video (features/start/pickWatch, PickMissedHint)
  "app.start.pickMissed": "Your video didn't arrive.",
  "app.start.pickMissedWhy": "Very large videos, like 4K at 60 fps, sometimes fail on iPhone and iPad. Free up some storage or film in 1080p, then pick it again.",
  "app.start.pickAnyway": "Pick anyway",
  "app.start.pickAnywayNote": "The video is converted first, which can take a few minutes. The list shows photos too.",
  "app.start.notVideo": "That's not a video. Pick a video file.",
  // A pick of a video whose cancelled upload still winds down after a while (features/start/StartScreen CANCEL_WAIT_MS)
  "app.start.pickBusy": "Your cancelled upload is still being removed. Pick the video again in a moment.",
  // iOS: an original over the upload cap (features/start/videoPicker originalTooBig)
  "app.start.pickTooBig": "This video is {size} GB, over the {max} GB limit. Pick it anyway to send a smaller, converted copy.",
  // No word from iOS for a long while (features/start/pickWatch STALL_MS), then "Pick anyway"
  "app.start.stillNothing": "Still nothing?",
  // iOS: the chooser without a format filter (3GP, AVI, WebM, MKV …)
  "app.start.format": "Format",
  "app.start.formatPortrait": "Vertical",
  "app.start.formatLandscape": "Horizontal",
  "app.start.formatOriginal": "Original",
  "app.start.verticalHint": "Your video is vertical, so Horizontal isn't available.",
  "app.start.language": "Language in the video",
  "app.start.languageAuto": "Cleo detects it",
  "app.start.uploading": "Upload progress",
  // {used}, {left}: minutes, one decimal at most (7.3).
  "app.start.usesMinutes": "This video uses {used} of your {left}\u00a0min.",
  // A video under a minute (GET /config min_charge_seconds)
  "app.start.countsAtLeast": "Every video counts as at least {minutes}\u00a0min.",
  "app.start.betaShortOne": "This video is {needed}\u00a0min long and you have {left}\u00a0beta minute left.",
  "app.start.betaShortOther": "This video is {needed}\u00a0min long and you have {left}\u00a0beta minutes left.",
  "app.start.betaMinimum": "Every video counts as at least {minutes}\u00a0min, more than you have left.",
  "app.start.betaUsedUp": "You have used up your beta minutes.",
  "app.start.betaRenews": "You get {total} new ones on {date}.",
  "app.start.keepOpen": "Keep this page open until your video has uploaded.",
  // {pct}: formatted for the language, percent sign included ("53%", "53 %")
  "app.start.resumeCard": "Upload of {name} stopped at {pct}. Choose the same video to continue.",
  "app.start.resumeChoose": "Choose the same video",
  "app.start.resumeDiscard": "Discard",
  // Choose captions (step 2): style tiles, more options, upload strip, go
  "app.start.chooseCaptions": "Choose captions",
  "app.start.noCaptions": "No captions",
  "app.start.lastUsed": "Last used",
  "app.start.yourDefault": "Your default",
  // The sample caption on every style tile: two short words
  "app.start.styleSample": "Hey everyone",
  "app.start.moreOptions": "More options",
  "app.start.captionsOnly": "Captions only, no cuts",
  // “Cleo cut” stays English: the screen draws it in the command's colour
  "app.start.captionsOnlyNote": "“Cleo cut” won't cut anything either. Only silence at the start and end is trimmed.",
  "app.start.captionsOnlyNeedsCaptions": "Only works with captions.",
  "app.start.removeFillers": "Cut out “um” and “uh”",
  "app.start.fillersNeedCuts": "Only works when Cleo cuts.",
  // The closed "More options" row sums up what differs from the defaults
  "app.start.summaryCaptionsOnly": "Captions only",
  "app.start.summaryFillersKept": "“Um” stays in",
  "app.start.go": "Let’s go",
  "app.start.goWaiting": "Starts after the upload",
  // {pct}: formatted for the language, percent sign included
  "app.start.uploadingPct": "Uploading · {pct}",
  // The upload's time left (features/upload/uploadSpeed): when it is done, never "… left" (that reads like the minutes)
  "app.start.uploadLeftOne": "Uploaded in about {n}\u00a0min",
  "app.start.uploadLeftOther": "Uploaded in about {n}\u00a0min",
  "app.start.uploadLeftSoon": "Almost uploaded",
  // … in its place until that is known, for an upload that was broken off
  // before (one line; the go button says to keep the page open)
  "app.start.uploadResumed": "Resuming where it stopped",
  // Several videos dropped at once: only the first goes up
  "app.start.oneVideo": "One video at a time.",
  "app.start.cancelUpload": "Cancel upload",
  "app.start.uploadedNote": "Your video has uploaded.",
  // Projects: an upload that waits for “Let’s go” (the screen was left first)
  "app.start.waitingForGo": "Waiting for “Let’s go”",
  "app.start.continueStart": "Continue",
  "app.picker.freeDuringBeta": "Free during beta",
  "app.picker.title": "What are you shipping?",
  "app.picker.subtitle":
    "Pick a workflow — CleoCuts pre-configures captions, format, and cleanup for the platform.",
  "app.picker.chipCaptions": "{style} captions",
  "app.picker.chipVoice": "\"Cleo cut\" on",
  "app.picker.customTitle": "Custom setup",
  "app.picker.customSub": "Pick every knob yourself — captions, cuts, formats",

  // ── Upload (choose a file) ──────────────────────────────────────────
  "app.upload.back": "Back",
  "app.upload.title": "Choose a video",
  "app.upload.hint":
    "MP4 or MOV from your phone or computer. Keep this page open until the upload has finished.",
  "app.upload.tapToChoose": "Tap to choose",
  "app.upload.orDrag": "or drag one in",
  "app.upload.privacyLink": "How we handle your videos",
  // The terms where an upload starts (features/start/TermsNotice): {terms} is the link to
  // the terms, which hold the minimum age and the rights to the video. A whole sentence,
  // full stop included: the v1 picker and file screen show it alone; at the foot of New
  // video's card the privacy link follows it after the full stop (nothing here accepts
  // the privacy notice)
  "app.upload.terms": "By uploading, you accept the {terms}.",
  "app.upload.termsLink": "Terms",
  // The legal line's second link, to /privacy (features/start/PickScreen)
  "app.upload.privacy": "Privacy",
  "app.upload.resuming":
    "Resuming the upload where it stopped. Keep this page open.",
  "app.upload.paused": "Waiting for connection… Continues automatically.",

  // ── Configure (custom settings) ─────────────────────────────────────
  "app.configure.back": "back",
  "app.configure.fileInfo": "{name} · {size} MB",
  "app.configure.captionStyle": "Caption style",
  "app.configure.captionPreviewAlt": "{style} caption preview",
  "app.configure.cutStyle": "Cut style",
  "app.configure.cleanup": "Cleanup",
  "app.configure.voiceTriggers": "Listen for \"Cleo cut\" / \"Cleo go\"",
  "app.configure.voiceTriggersDesc": "Auto-removes failed takes",
  "app.configure.removeFillers": "Remove filler words",
  "app.configure.removeFillersDesc": "Cuts out \"ähm\", \"uh\", \"like\"…",
  "app.configure.smartReframe": "Smart reframe",
  "app.configure.smartcam": "SmartCam face-tracking",
  "app.configure.smartcamDesc": "Auto-reframe for vertical/horizontal output",
  "app.configure.portrait": "portrait",
  "app.configure.landscape": "landscape",
  "app.configure.portraitDesc": "Vertical 9:16",
  "app.configure.landscapeDesc": "Horizontal 16:9",
  "app.configure.extraFormats": "Extra output formats",
  "app.configure.extraFormatsHint":
    "Primary export is your SmartCam format (or original aspect). Pick extra letterbox-padded versions for other platforms.",
  "app.configure.process": "Process video",

  // ── Done screen ─────────────────────────────────────────────────────
  "app.done.readyToPost": "Ready to post",
  "app.done.bonusClips": "Bonus clips",
  "app.done.aiPicked": "AI-picked",
  "app.done.captionSuggestion": "Caption suggestion",
  "app.done.copy": "copy",
  "app.done.downloadPrimary": "Download primary",
  "app.done.downloadFormat": "Download {format}",
  "app.done.mainEdit": "Main edit",
  "app.done.processAnother": "Process another",

  // ── Dashboard job cards ─────────────────────────────────────────────
  "app.card.noPreview": "no preview",
  "app.card.uploading.title": "Uploading",
  "app.card.uploading.sub": "Uploading — keep this page open and don't lock your phone.",
  "app.card.analyzing.title": "Analyzing",
  "app.card.analyzing.sub": "Transcribing and cutting pauses and filler words.",
  "app.card.reviewing.title": "Ready to edit",
  "app.card.reviewing.sub": "Tap to open the editor and fine-tune the cut.",
  "app.card.rendering.title": "Rendering",
  "app.card.rendering.sub": "Putting your final video together.",
  // Waiting for a free server slot (status "processing", message "queued")
  "app.card.queued.title": "Waiting in line (#{n})",
  "app.card.queued.titleNoPos": "Waiting in line",
  "app.card.queued.sub": "Lots of videos right now. Yours starts automatically, so you can leave this page.",
  "app.card.open": "Open",
  "app.card.remove": "Remove",
  "app.card.renderFailedNote": "Exporting didn't work. Your edits are saved. Try again.",

  // ── Captions tab ────────────────────────────────────────────────────
  "app.captions.styleHeading": "Caption style · {style}",
  "app.captions.appliedToOutput": "Applied to output",
  "app.captions.disabled": "Captions disabled for this render.",

  // ── Voice test (dialog) ─────────────────────────────────────────────
  "app.voice.title": "Test your voice",
  "app.voice.subtitle": "Say the commands — see if Cleo hears you.",
  "app.voice.close": "Close",
  "app.voice.heardYou": "Heard you!",
  "app.voice.listening": "Listening…",
  "app.voice.heardPrefix": "heard: ",
  "app.voice.permissionHint": "Uses your microphone. Your browser turns your speech into text: Chrome sends it to Google for that, Safari to Apple. Nothing goes to CleoCuts.",
  "app.voice.requesting": "Requesting…",
  "app.voice.start": "Start",
  "app.voice.denied": "Permission denied. Enable in browser settings + reload.",
  "app.voice.unsupported": "Not supported in this browser. Try Safari or Chrome.",
  "app.voice.done": "Done",
  "app.voice.cmd.start": "Begin your take",
  "app.voice.cmd.cut": "Redo, discard current take",
  "app.voice.cmd.keep": "Confirm take, next scene",
  "app.voice.cmd.finish": "End video, cut everything after",
  "app.voice.cmd.stop": "Skip one bad sentence (pair with “Cleo go”)",
  "app.voice.cmd.go": "Resume after “Cleo stop”",
  "app.crash.saving": "Saving your latest changes…",
  "app.crash.saved": "Your latest changes are saved.",
  "app.crash.unsaved": "Your latest changes may not have been saved.",
  "app.crash.body": "Reload the page to continue where you left off.",
  "app.crash.reload": "Reload page",

  // ── Error codes, warnings, stages (UX5, lib/errorKeys.ts) ────────
  "app.errors.noVideoTrack": "This is an audio file. CleoCuts needs a video with sound, so pick a video file instead. Nothing was charged.",
  "app.errors.videoTooShort": "This video is shorter than {min}\u00a0seconds, too short to cut. Nothing was charged.",
  "app.errors.processingInterrupted": "Processing was interrupted. Please upload the video again.",
  "app.errors.mediaUnavailable": "The original video is no longer available, so this project can't be edited again.",
  "app.errors.tooManyRenders": "Too many exports are running. Please wait until one has finished.",
  "app.errors.renderLimit": "This video has reached its export limit for today. Please try again tomorrow.",
  // {limit}: how often one video can be exported (3). {max}: the longest export in minutes (66).
  "app.errors.exportLimit": "All {limit} exports for this video are used.",
  "app.errors.timelineTooLong": "Your video is too long to export. The limit is {max}\u00a0min. Shorten it and export again.",
  // An export that stopped at a character no caption font has. {chars}: the characters
  "app.errors.captionCharacters": "Our captions can't show “{chars}”. Change the word or hide it.",
  "app.errors.staleRev": "This project was changed in another tab. Reload to see the latest version.",
  "app.errors.docNotReady": "This project isn't ready yet. Please try again in a moment.",
  "app.errors.refunded": "The minutes were credited back.",
  "app.errors.tryAnotherVideo": "Choose another video",
  "app.errors.appUpdated": "CleoCuts was just updated. Please reload the page and upload the video again.",
  "app.errors.emptyFile": "This file is empty. Please choose a video file.",
  "app.errors.betaFullToday": "The beta is full for today. Please try again tomorrow.",
  "app.errors.noAccess": "CleoCuts is a closed beta right now. Only approved accounts can upload and export videos.",
  "app.errors.usageLimit": "Your account has used a lot of processing power. New uploads and exports work again from {time}. Editing and downloads still work.",
  "app.warnings.scriptUnsupported": "Captions aren't available for this language's script yet.",
  "app.warnings.smartcamFailed": "Speaker tracking didn't work for this video, so it was centre-cropped.",
  // A film that was copied only in part: a note in the editor and under the Vorschau's frame
  "app.warnings.videoIncomplete": "The file is incomplete: the end is missing. Copy the video again and upload it once more.",
  "app.audio.silent": "Audio looks silent — check that your microphone is on and not muted.",
  "app.audio.quiet": "Audio is very quiet — speak closer to the microphone next time.",
  "app.audio.clipping": "Audio is clipping at peaks — the recording is too loud, expect distortion.",
  "app.stage.queued": "Waiting for a free slot",
  "app.stage.analyze.normalize": "Preparing your video",
  "app.stage.analyze.smartcam": "Tracking the speaker",
  "app.stage.analyze.transcribe": "Transcribing",
  "app.stage.analyze.cleanup": "Polishing the transcript",
  "app.stage.analyze.cuts": "Finding the cuts",
  "app.stage.analyze.captions": "Preparing captions",
  "app.stage.analyze.done": "Ready to review",
  "app.stage.render.prepare": "Preparing the export",
  "app.stage.render.captions": "Adding captions ({i}/{n})",
  "app.stage.render.encode": "Exporting",
  "app.stage.render.hooks": "Cutting highlights",
  "app.stage.render.finish": "Finishing up",

  // ── Projects, processing view (UX12) ────────────────────────────────
  "app.header.projects": "Projects",
  "app.projects.title": "Projects",
  "app.projects.empty": "No projects yet",
  "app.projects.emptyBody": "Upload a video. Cleo cuts it and adds captions.",
  "app.projects.readyNow": "Ready",
  "app.projects.announceReady": "“{name}” is ready",
  "app.projects.announceFailed": "“{name}” failed",
  "app.projects.announceUploadStopped": "Upload of “{name}” stopped",
  "app.projects.announceExported": "“{name}” has been exported",
  "app.projects.announceExportFailed": "“{name}” couldn't be exported",
  "app.projects.announceDeleted": "“{name}” deleted",
  "app.projects.canClose": "You can close this page.",
  "app.relative.justNow": "just now",
  "app.projects.expiredGroup": "Expired ({count})",
  "app.projects.expiredNote": "Projects are deleted {days} days after their last change, files included.",
  "app.projects.allExpired.title": "Your projects were deleted after {days} days",
  "app.projects.allExpired.body": "Projects are kept for {days} days after their last change. Upload a video to start a new one.",
  // The storage rule (GET /config storage): the recording {edit} days after the upload, the finished video {keep} days after the last export.
  // Also under an expired project of the editor. Without the rule: the lines above.
  "app.projects.allExpired.titleStorage": "Your projects were deleted",
  "app.projects.storageNote": "We delete the recording {edit} days after the upload and the finished video {keep} days after the last export.",
  "app.projects.badge.uploadFailed": "Upload stopped",
  "app.projects.badge.checking": "Checking…",
  "app.projects.badge.processing": "Processing",
  "app.projects.badge.ready": "Ready to edit",
  "app.projects.badge.edited": "Edited since export",
  "app.projects.badge.exporting": "Exporting",
  "app.projects.badge.exported": "Exported",
  "app.projects.badge.failed": "Failed",
  "app.projects.badge.expired": "Expired",
  "app.projects.badge.expiresToday": "Expires today",
  "app.projects.badge.expiresOne": "Expires in {n} day",
  "app.projects.badge.expiresOther": "Expires in {n} days",
  // Under a project's name while the storage rule holds: until when it can be edited, then until when its finished video
  // can be downloaded. {date}: day and month ("January 21"). In the last 7 days how many are left, in orange.
  "app.projects.date.edit": "Edit until {date}",
  "app.projects.date.editDaysOne": "{n} day left to edit",
  "app.projects.date.editDaysOther": "{n} days left to edit",
  "app.projects.date.editToday": "Last day to edit",
  "app.projects.date.goneOne": "Will be deleted in {n} day.",
  "app.projects.date.goneOther": "Will be deleted in {n} days.",
  "app.projects.date.goneToday": "Will be deleted today.",
  "app.projects.date.notExported": "Not exported yet.",
  "app.projects.date.download": "Download until {date}",
  "app.projects.uploadKeepOpen": "Keep this tab open until the upload is done.",
  "app.projects.uploadKeepOpenPhone": "Keep this tab open. If you leave, the upload continues when you come back; if it stopped, pick the same file again to resume.",
  "app.projects.openAria": "Open {name}",
  "app.projects.menuAria": "More for {name}",
  "app.projects.cancel": "Cancel",
  "app.projects.retry": "Try again",
  "app.projects.pickAgain": "Pick the same file again to continue the upload",
  "app.projects.copyMismatch": "This copy doesn’t match “{name}”. The iPhone may have converted it again. Upload it from the start?",
  "app.projects.copyMismatchOther": "That isn’t “{name}”. Choose it again to continue, or upload this file from the start.",
  "app.projects.otherUpload": "This is the video of another stopped upload (“{name}”). Continue it on its own tile.",
  "app.projects.fromStartConfirm": "This gives up the stopped upload at {pct}% for good. Upload the new file from the start?",
  "app.projects.fromStartYes": "Yes, from the start",
  "app.projects.uploadFromStart": "Upload from the start",
  "app.projects.resumeAt": "Stopped at {pct}. Choose the same video to continue.",
  "app.projects.resume": "Continue upload",
  "app.projects.download": "Download",
  "app.projects.copyText": "Copy post text",
  "app.projects.copied": "Copied",
  "app.projects.copyNone": "No post text for this video",
  "app.projects.rename": "Rename",
  "app.projects.editAgain": "Edit again",
  "app.projects.delete": "Delete",
  "app.projects.renameTitle": "Rename project",
  "app.projects.renameLabel": "Name",
  "app.projects.renameFailed": "Couldn't rename it right now. Please try again.",
  "app.projects.save": "Save",
  "app.projects.deleteTitle": "Delete “{name}”?",
  "app.projects.deleteBody": "The video, its edits and exports are removed from our servers. This can't be undone.",
  "app.projects.deleteStops": "Cleo stops working on it.",
  "app.projects.starting": "Starting…",
  "app.projects.loadFailed": "Couldn't load your projects. Check your connection and try again.",
  "app.projects.cancelTooLate": "Already processing. It couldn't be cancelled any more.",
  "app.projects.copyManual": "Select the text and copy it.",
  "app.projects.report": "Report a problem",
  "app.projects.reportSubject": "Problem with CleoCuts ({code})",
  "app.processing.step.uploaded": "Uploaded",
  "app.processing.etaMinutesOne": "About {n} min left",
  "app.processing.etaMinutesOther": "About {n} min left",
  "app.processing.etaUnderMinute": "Less than a minute left",
  "app.processing.etaAlmost": "Almost done",
  "app.processing.slow": "Taking longer than usual. It's still working.",
  // A project's row on Projects: the first sentence only (one line on a phone); its preview says it all.
  "app.projects.slow": "Taking longer than usual.",
  "app.processing.closeTab": "You can close this page. Your video will be waiting in Projects.",
  "app.processing.closeTabExport": "You can close this page. Your video will be waiting in Projects.",
  // ── UX11: export sheet, Done view, re-edit ─────────────────────────
  "app.export.title": "Export video",
  "app.export.exportingTitle": "Exporting…",
  "app.export.doneTitle": "Your video is ready",
  "app.export.failedTitle": "Export failed",
  "app.export.saving": "Saving your edit…",
  "app.export.starting": "Starting the export…",
  "app.export.leave": "Leave (the export continues)",
  // Under Export: a video can be exported 3 times, then never again. "last" and its hint stand together, so do "none" and its text.
  "app.export.left": "{left} of {total} exports left",
  "app.export.last": "Last export for this video.",
  "app.export.lastHint": "Watch it all the way through first.",
  "app.export.none": "All {total} exports used",
  "app.export.noneText": "Upload the video again to make a new version.",
  "app.export.lastVersion": "Download the last version",
  "app.export.previousStays": "Your previous export stays available until this one is done.",
  "app.export.cancel": "Cancel",
  "app.export.exportNow": "Export now",
  "app.export.canLeave": "You can leave this page. The export continues and shows up in your projects.",
  "app.export.queued": "Waiting for a free slot (number {n} in line)",
  "app.export.failedAgain": "The export failed again. We've been notified.",
  "app.export.editsSafe": "Your edits are saved.",
  "app.export.tryAgain": "Try again",
  // Before an export: its resolution, offered up to the video's own. 2160 = 4K.
  "app.export.quality": "Quality",
  "app.export.quality720": "720p",
  "app.export.quality1080": "1080p",
  "app.export.quality2160": "4K",
  "app.done.play": "Play",
  "app.done.preparing": "Preparing…",
  // {pct}: formatted for the language, percent sign included ("42%", "42 %")
  "app.done.preparingPct": "Preparing… {pct}",
  "app.done.download": "Download",
  // The editor's Done view on a phone: the file couldn't be fetched (three tries) or the share sheet
  // refused it; this line under the downloads, the main one in the button's place
  "app.done.shareFailed": "Couldn't get the video ready to share. Download it instead.",
  "app.done.video": "Video",
  "app.done.postText": "Text for your post",
  // A quiet label under that text, never in what is copied (EU AI Act, Art. 50).
  "app.done.aiText": "Written by AI",
  "app.done.copyText": "Copy",
  "app.done.copied": "Copied",
  // A phone's button under Share: copies the post text (caption and hashtags) for the app it is shared to.
  "app.done.copyPostText": "Copy text",
  // Under Share on a phone: the video came in after the tap counted no more, so that tap could not open the share sheet.
  "app.done.tapAgain": "Ready. Tap again to share.",
  "app.done.postPlaceholder": "Write the text for your post…",
  "app.done.saving": "Saving…",
  "app.done.saved": "Saved",
  "app.done.saveFailed": "Couldn't save the text. Copy it to keep it.",
  "app.done.captionFiles": "Caption files",
  "app.done.editAgain": "Edit again",
  "app.done.newVideo": "New video",
  // Under "Edit again", greyed out: the time to edit is over. Under the title: until when the finished video stays.
  "app.done.editEnded": "Was possible until {date}",
  "app.done.videoUntil": "Finished video until {date}",
  "app.done.videoMissing": "The finished video is no longer available.",
  // After videoMissing while it can still be exported again. {edit}: app.done.editAgain.
  "app.done.videoMissingAgain": "Use “{edit}” to export it once more.",
  "app.done.cleoCutTip": "Tip: say “Cleo cut” while recording to throw away a botched take. CleoCuts removes it for you.",
  "app.done.dismiss": "Dismiss",
  "app.done.surveyQuestion": "Did you have to edit this video anywhere else?",
  "app.done.surveyYes": "Yes",
  "app.done.surveyNo": "No",
  "app.done.surveyWhat": "What did you change? (optional)",
  "app.done.surveySend": "Send",
  "app.done.surveyThanks": "Thanks, that helps us a lot.",
  // The screen after an export ("Exportiert"): header, close, the big share, the platform row and its hints.
  "app.done.title": "Exported",
  "app.done.close": "Done",
  "app.done.share": "Share",
  "app.done.shareTo": "Share to",
  // A platform button's name; {platform}: TikTok, Instagram, YouTube Shorts, WhatsApp.
  "app.done.shareOn": "Share to {platform}",
  // Hints under the platform row (a computer); {platform}: TikTok, Instagram, YouTube, WhatsApp.
  "app.done.hint.desktop": "Downloading the video. {platform} opens in a new tab.",
  "app.done.hint.tab": "{platform} opens in a new tab.",
  "app.reedit.banner": "You're editing an exported video. The previous export stays available until you export again.",
  "app.reedit.captionsKept": "Its captions keep the look of the first export.",

  // ── Preview screen (/app/p/[id]) ────────────────────────────────────
  // Opens the editor: fix captions, bring back a cut
  "app.preview.emptyTitle": "Nothing to watch yet",
  "app.preview.emptyBody": "Upload a video and you'll see it here.",
  "app.preview.uploading": "Your video is still uploading.",
  "app.preview.refine": "Fine-tune",
  // The play button while the video plays
  "app.preview.pause": "Pause",
  "app.preview.fullscreen": "Full screen",
  "app.preview.exitFullscreen": "Exit full screen",
  // Projects on the old caption engine: the preview shows no captions
  "app.preview.captionsAfter": "You'll see the captions once it's exported.",
  "app.preview.preparing": "The preview is still being prepared.",
  // In the frame: the server couldn't build the preview of the edit (asked twice); Export still renders it
  "app.preview.unavailable": "The preview couldn't be made. Your edits are saved.",
  "app.preview.offline": "Can't reach the server right now. We'll keep trying.",
  // iPhone / iPad, under "Download" when "Share" gave up (the file couldn't be fetched in three
  // tries, or the share sheet refused it): Download saves to Files, not Photos. Files is the iOS
  // app's name in the language
  "app.preview.saveFailed": "Couldn't get the video ready to share. Download saves it to Files instead.",
  // Changed after an export: the file exported before
  "app.preview.previousVersion": "Download the previous version",
  // This browser kept changes (timeline or text) the server doesn't have yet; the editor restores them
  "app.preview.unsavedHere": "This device has changes that aren't saved yet. Open Fine-tune so they're included.",
  "app.preview.openRefine": "Open Fine-tune",
  // The export waits until the editor's last changes are saved
  "app.preview.saving": "Saving changes…",
  "app.preview.stillSaving": "Your last changes are still being saved. Try again in a moment.",
  // Export refused (422 needs_editor): sentence edits of a project without an edit document; only Fine-tune's export has them
  "app.preview.needsEditor": "Export your text edits from Fine-tune.",
  // A word our captions can't show: a character no caption font has. {word}: the word, {chars}: the
  // characters in it (when the rest can be shown). An export would stop there. In the editor's banner and
  // the export sheet, each time with the way out; in the Vorschau, above "Open Fine-tune"
  "app.captions.cantShow": "Our captions can't show “{word}”.",
  "app.captions.cantShowIn": "Our captions can't show “{chars}” in “{word}”.",
  "app.captions.cantShowWay": "Change the word or hide it, or the export won't work.",
  "app.captions.cantShowRefine": "Change the word in Fine-tune or hide it there. Then you can export.",
  // The button beside it: goes to the word in the Text tab
  "app.captions.showWord": "Show the word",
  // Languages without captions (Thai, Arabic …). {lang}: the language's name as it stands in a sentence.
  // Under the spoken language on Hochladen, under the Vorschau's frame, in the editor's Text and Style tabs
  "app.captions.noneFor": "There are no captions for {lang} yet. Cutting and exporting still work.",
};
