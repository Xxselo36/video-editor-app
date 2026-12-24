/**
 * Does the browser ask before it leaves a page that would lose something: a
 * running upload (features/upload/uploadManager), edits the server hasn't got
 * (the editor)? Not when the page has to go and whoever stays is stuck: its
 * account is deleted (features/settings/leaveAccount), or somebody else has
 * signed in (components/auth/onePerson).
 */
export const unload = { asks: true };
