import type { Dict } from "../en";
import { ruApp } from "./app";
import { ruDeleting } from "./deleting";
import { ruEditor } from "./editor";
import { ruMail } from "./mail";
import { ruLanding } from "./landing";
import { ruSite } from "./site";

export const ru: Dict = { ...ruSite, ...ruLanding, ...ruApp, ...ruDeleting, ...ruEditor, ...ruMail };
