// Cloud sessions ship a headless Chrome; use it when it is there so
// Remotion does not try to download its own. Elsewhere: undefined.
import fs from "node:fs";
import path from "node:path";

export const findBrowser = () => {
  const base = "/opt/pw-browsers";
  if (!fs.existsSync(base)) return undefined;
  for (const dir of fs.readdirSync(base)) {
    if (!dir.startsWith("chromium_headless_shell-")) continue;
    const bin = path.join(base, dir, "chrome-headless-shell-linux64", "chrome-headless-shell");
    if (fs.existsSync(bin)) return bin;
  }
  return undefined;
};
