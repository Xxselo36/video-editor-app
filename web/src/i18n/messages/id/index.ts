import type { Dict } from "../en";
import { idApp } from "./app";
import { idDeleting } from "./deleting";
import { idEditor } from "./editor";
import { idMail } from "./mail";
import { idLanding } from "./landing";
import { idSite } from "./site";

export const id: Dict = { ...idSite, ...idLanding, ...idApp, ...idDeleting, ...idEditor, ...idMail };
