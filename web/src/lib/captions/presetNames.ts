/**
 * TEMPORARY until UT5 wires i18n: German and English display names for
 * the caption presets. The product reads names through the i18n keys
 * `captions.preset.<id>.name` / `.desc` (presets.ts `listPresets`); the
 * 14 message files get these keys in UT5, then this file goes.
 * Names describe the look only — never a real person (PLAN 2.3).
 */
import type { PresetId } from "./types";

type Names = { name: string; desc: string };

export const PRESET_NAMES: Record<"de" | "en", Record<PresetId, Names>> = {
  en: {
    power: { name: "Power", desc: "Bold capitals, thick outline, the spoken word in yellow, numbers in green" },
    mega: { name: "Mega", desc: "Loud comic capitals from yellow to orange with a violet edge; the active word jumps bigger, in white" },
    clipper: { name: "Clipper", desc: "Comic font, the active word in neon green" },
    karaoke: { name: "Karaoke", desc: "The whole line is visible in a blue outline; spoken words fill with yellow" },
    boxed: { name: "Highlight Box", desc: "The active word sits on a rounded violet box" },
    punch: { name: "One Word", desc: "One big word at a time; numbers in yellow" },
    reveal: { name: "Word by Word", desc: "Words appear as they are spoken, dark on turquoise strips" },
    neon: { name: "Neon", desc: "Capitals glowing pink like a neon sign; the active word in light blue" },
    gradient: { name: "Sunset", desc: "Yellow through pink to violet in heavy capitals" },
    elegant: { name: "Elegant", desc: "Serif italic in warm gold, soft fade-in" },
    subtitle: { name: "Subtitle Bar", desc: "Classic subtitles on a translucent black bar" },
    minimal: { name: "Minimal", desc: "Plain white text with a soft shadow" },
    edge: { name: "Color Edge", desc: "Tall black capitals in a bright turquoise edge. The spoken word lights up all over." },
    extrude: { name: "3D", desc: "White capitals on a deep pink block. The spoken word pops out further." },
    marker: { name: "Marker", desc: "The spoken word gets a yellow highlighter stroke, like notes in a textbook." },
    underline: { name: "Underline", desc: "Clean text. An orange line grows under the spoken word." },
    metal: { name: "Metal", desc: "Polished silver capitals. The spoken word turns to gold." },
    glitch: { name: "Glitch", desc: "Capitals with a red and cyan split. The spoken word glitches harder." },
    headline: { name: "Headline", desc: "Tall newspaper capitals on white strips. The spoken word in red." },
    sticker: { name: "Sticker", desc: "Pink letters cut out like a sticker, white border and all. The line bounces in." },
    banner: { name: "Banner", desc: "White capitals on red labels, one per line. The spoken word in yellow." },
    comic: { name: "Comic", desc: "Straight out of a comic book: black lettering in a yellow caption box. The spoken word in red." },
    pills: { name: "Word Pills", desc: "Every word on its own white pill. The spoken word's pill turns pink." },
    scribble: { name: "Scribble", desc: "Clean text. A red pen circles the spoken word." },
    card: { name: "Follow Along", desc: "Dark text on a white card: words still to come wait in grey, the spoken one in violet." },
    chat: { name: "Chat", desc: "Your words in a blue message bubble that springs in." },
    news: { name: "News Bar", desc: "Condensed capitals on a full-width navy bar with a red top line." },
    cinema: { name: "Cinema", desc: "Movie-night subtitles: a light serif in pale yellow on a black letterbox strip." },
    lightbold: { name: "Light & Bold", desc: "Thin lowercase. The spoken word turns bold." },
    serifmix: { name: "Serif Mix", desc: "Thin italic serif. The spoken word steps out in bold block letters." },
    magazine: { name: "Magazine", desc: "Like a cover line: white capitals on black bars, the spoken word in a bold italic serif." },
    script: { name: "Script", desc: "Flowing brush lettering. The spoken word in soft pink." },
    notes: { name: "Notes", desc: "Lowercase handwriting, like a note to yourself. The spoken word in yellow." },
    retro: { name: "Retro", desc: "Seventies poster letters: cream, rounded serif, orange and brown drop shadows. The spoken word in turquoise." },
    typewriter: { name: "Typewriter", desc: "Typewriter letters on strips of cream paper. Each word clacks in as it is spoken." },
    pixel: { name: "8-Bit", desc: "Chunky pixel letters like an old console. The spoken word in cyan." },
    terminal: { name: "Terminal", desc: "Green screen letters on black, typed in as you speak. The spoken word is selected." },
    none: { name: "Off", desc: "No captions" },
  },
  de: {
    power: { name: "Power", desc: "Fette Großbuchstaben, dicke Kontur, das gesprochene Wort gelb, Zahlen grün" },
    mega: { name: "Mega", desc: "Laute Comic-Großbuchstaben von Gelb zu Orange mit violettem Rand; das aktive Wort springt größer und wird weiß" },
    clipper: { name: "Clipper", desc: "Comic-Schrift, das aktive Wort neongrün" },
    karaoke: { name: "Karaoke", desc: "Die ganze Zeile ist sichtbar, mit blauer Kontur; gesprochene Wörter füllen sich gelb" },
    boxed: { name: "Highlight-Box", desc: "Das aktive Wort liegt auf einem abgerundeten violetten Kasten" },
    punch: { name: "Ein Wort", desc: "Ein großes Wort nach dem anderen; Zahlen gelb" },
    reveal: { name: "Wort für Wort", desc: "Wörter erscheinen, wie sie gesprochen werden, dunkel auf türkisen Streifen" },
    neon: { name: "Neon", desc: "Großbuchstaben, die pink leuchten wie Neonröhren; das aktive Wort hellblau" },
    gradient: { name: "Sunset", desc: "Farbverlauf von Gelb über Pink zu Violett in fetten Großbuchstaben" },
    elegant: { name: "Elegant", desc: "Serifen-Kursive in warmem Gold, weiches Einblenden" },
    subtitle: { name: "Klassisch", desc: "Klassische Untertitel auf halbtransparentem schwarzem Balken" },
    minimal: { name: "Minimal", desc: "Schlichte weiße Schrift mit weichem Schatten" },
    edge: { name: "Farbkontur", desc: "Hohe schwarze Großbuchstaben mit leuchtend türkisem Rand. Das gesprochene Wort leuchtet ganz." },
    extrude: { name: "3D", desc: "Weiße Großbuchstaben auf tiefem pinkem Block. Das gesprochene Wort ragt weiter heraus." },
    marker: { name: "Textmarker", desc: "Das gesprochene Wort bekommt einen gelben Textmarker-Strich, wie im Schulbuch." },
    underline: { name: "Unterstrichen", desc: "Klare Schrift. Unter dem gesprochenen Wort wächst eine orange Linie." },
    metal: { name: "Metall", desc: "Polierte Silber-Großbuchstaben. Das gesprochene Wort wird zu Gold." },
    glitch: { name: "Glitch", desc: "Großbuchstaben mit rot-cyanem Versatz. Das gesprochene Wort flackert stärker." },
    headline: { name: "Schlagzeile", desc: "Hohe Zeitungs-Großbuchstaben auf weißen Streifen. Das gesprochene Wort rot." },
    sticker: { name: "Sticker", desc: "Pinke Buchstaben wie ausgeschnitten, mit weißem Rand. Die Zeile federt herein." },
    banner: { name: "Banner", desc: "Weiße Großbuchstaben auf roten Etiketten, eins pro Zeile. Das gesprochene Wort gelb." },
    comic: { name: "Comic", desc: "Wie aus dem Comicheft: schwarze Schrift im gelben Erzählkasten. Das gesprochene Wort rot." },
    pills: { name: "Wort-Chips", desc: "Jedes Wort auf eigenem weißem Chip. Beim gesprochenen Wort wird der Chip pink." },
    scribble: { name: "Kringel", desc: "Klare Schrift. Ein roter Stift kringelt das gesprochene Wort ein." },
    card: { name: "Mitlesen", desc: "Dunkle Schrift auf weißer Karte: kommende Wörter warten grau, das gesprochene ist violett." },
    chat: { name: "Chat", desc: "Deine Worte in einer blauen Nachrichtenblase, die hereinfedert." },
    news: { name: "News-Balken", desc: "Schmale Großbuchstaben auf dunkelblauem Balken über die ganze Breite, oben eine rote Linie." },
    cinema: { name: "Kino", desc: "Wie im Kinosaal: zarte Serifenschrift in Hellgelb auf schwarzem Letterbox-Streifen." },
    lightbold: { name: "Dünn & Fett", desc: "Dünne Kleinbuchstaben. Das gesprochene Wort wird fett." },
    serifmix: { name: "Serifen-Mix", desc: "Feine kursive Serifenschrift. Das gesprochene Wort tritt in fetter Blockschrift hervor." },
    magazine: { name: "Magazin", desc: "Wie eine Titelzeile: weiße Großbuchstaben auf schwarzen Balken, das gesprochene Wort in fetter Kursiv-Serife." },
    script: { name: "Schreibschrift", desc: "Schwungvolle Pinselschrift. Das gesprochene Wort zartrosa." },
    notes: { name: "Notizen", desc: "Handschrift in Kleinbuchstaben, wie eine Notiz an dich selbst. Das gesprochene Wort gelb." },
    retro: { name: "Retro", desc: "Schrift wie ein 70er-Poster: Creme, runde Serifen, orange-braune Schatten. Das gesprochene Wort türkis." },
    typewriter: { name: "Schreibmaschine", desc: "Schreibmaschinenschrift auf cremefarbenen Papierstreifen. Jedes Wort wird beim Sprechen eingetippt." },
    pixel: { name: "8-Bit", desc: "Grobe Pixelschrift wie auf einer alten Konsole. Das gesprochene Wort cyan." },
    terminal: { name: "Terminal", desc: "Grüne Bildschirmschrift auf Schwarz, getippt beim Sprechen. Das gesprochene Wort ist markiert." },
    none: { name: "Aus", desc: "Keine Untertitel" },
  },
};

export function presetName(id: PresetId, lang: string): Names {
  return (lang.toLowerCase().startsWith("de") ? PRESET_NAMES.de : PRESET_NAMES.en)[id];
}
