import type { Dict } from "../en";
import { nlApp } from "./app";
import { nlDeleting } from "./deleting";
import { nlEditor } from "./editor";
import { nlMail } from "./mail";
import { nlLanding } from "./landing";
import { nlSite } from "./site";

export const nl: Dict = { ...nlSite, ...nlLanding, ...nlApp, ...nlDeleting, ...nlEditor, ...nlMail };
