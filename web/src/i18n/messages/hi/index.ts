import type { Dict } from "../en";
import { hiApp } from "./app";
import { hiDeleting } from "./deleting";
import { hiEditor } from "./editor";
import { hiMail } from "./mail";
import { hiLanding } from "./landing";
import { hiSite } from "./site";

export const hi: Dict = { ...hiSite, ...hiLanding, ...hiApp, ...hiDeleting, ...hiEditor, ...hiMail };
