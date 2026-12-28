/**
 * Note: When using the Node.JS APIs, the config file
 * doesn't apply. Instead, pass options directly to the APIs.
 *
 * All configuration options: https://remotion.dev/docs/config
 */

import { Config } from "@remotion/cli/config";
import fs from "node:fs";
import path from "node:path";

Config.setRspack(true);
Config.setVideoImageFormat("jpeg");
Config.setOverwriteOutput(true);
Config.setDefaultPremountInSeconds(2);

// Cloud sessions ship a headless Chrome: use it when it is there, so
// Remotion does not try to download its own. Same lookup as
// scripts/browser.mjs.
const browsers = "/opt/pw-browsers";
if (fs.existsSync(browsers)) {
  for (const dir of fs.readdirSync(browsers)) {
    const bin = path.join(browsers, dir, "chrome-headless-shell-linux64", "chrome-headless-shell");
    if (dir.startsWith("chromium_headless_shell-") && fs.existsSync(bin)) {
      Config.setBrowserExecutable(bin);
      break;
    }
  }
}
// 3D scenes render with software WebGL, so no graphics card is needed.
Config.setChromiumOpenGlRenderer("swangle");
