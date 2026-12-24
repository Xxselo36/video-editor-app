/**
 * English strings of what deletes: the dialogs of "Alle meine Projekte
 * löschen" and "Konto löschen" (features/settings; their rows' names are in
 * ./app.ts) and the page after an account was deleted (/deleted). Not part of
 * `en` (bundled with every page): their chunks register them (i18n
 * registerEnglish).
 */
export const enDeleting = {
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
  "app.settings.deleteAccount.title": "Delete your account?",
  "app.settings.deleteAccount.body": "Your account and all projects and videos are gone then. This can't be undone.",
  "app.settings.deleteAccount.beta": "After that you only get back in if we approve your address again.",
  "app.settings.deleteAccount.plan": "Your plan then ends at once, with no money back.",
  "app.settings.deleteAccount.planWaits": "Your plan hasn't started yet. It then ends, and you get all your money back.",
  "app.settings.deleteAccount.cancel": "If you cancel it instead, it runs until {date}.",
  "app.settings.deleteAccount.cancelOpen": "If you cancel it instead, it runs to the end of the paid month.",
  "app.settings.deleteAccount.cancelUnpaid": "If you cancel it instead, it ends at once, too. Your account and your projects stay.",
  "app.settings.deleteAccount.cancelled": "You have already cancelled it: it runs until {date}.",
  "app.settings.deleteAccount.withdraw": "You can still withdraw until {date}. Then you get money back.",
  "app.settings.deleteAccount.withdrawOpen": "You can still withdraw. Then you get money back.",
  "app.settings.deleteAccount.confirmPlan": "End plan and delete account",
  "app.settings.deleteAccount.running": "Deleting your account…",
  "app.settings.deleteAccount.notNow": "That doesn't work right now. Nothing was deleted. Try again in a few minutes.",
  "app.settings.deleteAccount.noAnswer": "CleoCuts isn't answering. Check your internet connection and try again. If it fails again, write to us: {email}",
  "app.settings.deleteAccount.failed": "That didn't work. Try again. If it fails again, write to us: {email}",
  "common.accountDeleted.title": "Your account is deleted",
  "common.accountDeleted.body": "Your projects and videos too. If there are many, that takes a few more minutes. It goes by itself.",
  "common.accountDeleted.plan": "Your plan has ended, and nothing more is charged. You get an email about it.",
};
