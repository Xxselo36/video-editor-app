import type { Dict } from "../en";
import { ptApp } from "./app";
import { ptDeleting } from "./deleting";
import { ptEditor } from "./editor";
import { ptMail } from "./mail";
import { ptLanding } from "./landing";
import { ptSite } from "./site";

export const pt: Dict = { ...ptSite, ...ptLanding, ...ptApp, ...ptDeleting, ...ptEditor, ...ptMail };
