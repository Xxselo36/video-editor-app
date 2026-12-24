import type { Dict } from "../en";
import { deApp } from "./app";
import { deDeleting } from "./deleting";
import { deEditor } from "./editor";
import { deMail } from "./mail";
import { deLanding } from "./landing";
import { deSite } from "./site";

export const de: Dict = { ...deSite, ...deLanding, ...deApp, ...deDeleting, ...deEditor, ...deMail };
