"""The rules that cut by the words themselves leave right words alone, in
every language, and still cut a real "ähm": src/filler_detection.py (false
starts: test_false_starts.py). A sentence here is a transcript as Whisper
writes it: marks on the words, touching times, no probability per word
(Groq's read 1.0)."""
from __future__ import annotations

import pytest

from backend import doc as D
from src.audio import AudioAnalyzer
from src.filler_detection import FillerDetector, _is_vocalisation
from src.voice_triggers import collect_whisper_words


def heard(text: str, lang: str | None) -> dict:
    """`text` as one transcript, 0.3 s a word; "|" is a halt of 0.3 s.
    Japanese, Chinese and Thai come character by character."""
    tokens = text.split()
    if lang in ("ja", "zh", "th"):
        tokens = []
        for ch in text.replace(" ", ""):
            if tokens and ch in "、。，・":
                tokens[-1] += ch
            else:
                tokens.append(ch)
    words, t = [], 1.0
    for token in tokens:
        if token == "|":
            t += 0.3
            continue
        words.append({"word": token, "start": round(t, 2), "end": round(t + 0.3, 2),
                      "probability": 1.0})
        t += 0.3
    return {"language": lang, "segments": [{"words": words, "text": text,
                                            "start": 1.0, "end": t}]}


def left(tr: dict, cuts) -> str:
    """The words whose middle no cut covers."""
    return " ".join(
        w["word"] for seg in tr["segments"] for w in seg["words"]
        if not any(a <= (w["start"] + w["end"]) / 2 <= b for a, b, *_ in cuts))


def without_fillers(text: str, lang: str | None) -> str:
    tr = heard(text, lang)
    return left(tr, [(f.start, f.end) for f in FillerDetector().detect_fillers(tr)])


# ── fillers ──────────────────────────────────────────────────────────

RIGHT_WORDS = [
    ("pt", "Eu vi um homem com um cão, em casa."),
    ("nl", "Er is geen bewijs dat er een aanval komt."),
    ("da", "Det er sjældent, men der er en grund."),
    ("no", "Han er her, og hun er der."),
    ("is", "Hér er rætt um bóluefni."),
    ("sv", "Jag litar på er. Huden är öm."),
    ("cy", "Er mwyn dysgu mae er budd i bawb."),
    ("sl", "Zdrav um je dar."),
    ("tr", "Er ya da geç gelir. Ah nasıl güldük!"),
    ("ca", "Heu de començar avui."),
    ("de", "Das Heu liegt um fünf am Hof, das ist eh klar."),
    ("fr", "Ah bon ? Oh là là, ah oui, eh bien."),
    ("es", "Ah, se me olvidó. Oh, qué bien, ¿eh? ¡Eh!"),
    ("it", "Ah, ho capito. Bello, eh?"),
    ("pl", "Ah, dobrze. Oh, nie!"),
    ("id", "Ah, jangan begitu. Oh, begitu."),
    ("ru", "Это было в пятом веке до н. э. и позже."),
    ("tr", "Bir 36x24 mm negatif, 5 mm film."),
    ("xx", "um er like oh ah em heu actually"),
    (None, "um er like oh ah em heu actually"),
    # English words that fill only here and there
    ("en", "I like it, you know what kind of person I mean."),
    ("en", "Actually, he sort of actually liked legs like these."),
    ("en", "You see, she said it literally happened."),
    ("en", "He was in the ER at the UM."),
    ("en", "If you know, you know."),
    ("en", "Songs by Umm Kulthum. To err is human."),
    ("en", "I bought apples and um, pears.", "I bought apples and pears."),
    ("de", "Äpfel und ähm, Birnen, ähm dann Kirschen.",
     "Äpfel und Birnen, dann Kirschen."),
]


@pytest.mark.parametrize("case", RIGHT_WORDS, ids=lambda c: f"{c[0]}: {c[1][:24]}")
def test_right_words_are_no_fillers(case):
    lang, text, *want = case
    assert without_fillers(text, lang) == (want[0] if want else text)


HESITATIONS = {
    "de": "Äh, ähm, öhm, ääähm, hm, ehm, mhm, uh, ah, eh,",
    "en": "Um, uh, uhm, er, erm, hmm, mm, ah, umm, ummm, uum, errr,",
    "es": "Eh, em, ehm, eeeh, emmm, mmm, uhm, um,",
    "fr": "Euh, heu, hum, euuuh, hmm, uh, um,",
    "it": "Ehm, eh, em, uhm, mmm, ehmm, um,",
    "pt": "Hum, ahn, ã, ãh, uhn, hmm, eh,",
    "nl": "Eh, ehm, euh, euhm, uh, uhm, hmm, um,",
    "pl": "Yyy, eee, yy, ym, hmm, ee, um,",
    "tr": "Iıı, ııı, eee, ıhm, hımm, ee,",
    "ru": "Э, эм, ээ, э-э-э, эмм, хм, ммм, гм,",
    # nobody listed these: what is a word in no language
    "sv": "Öh, öhm, ehm, hmm, äh,",
    "da": "Øh, øhm, hmm,",
    "cs": "Ehm, eee, hmm,",
    "ro": "Ăă, ăăă, hmm,",
    "uk": "Гм, ммм, хм,",
    None: "Uh, uhm, ähm, ehm, hmm, eee,",
}


@pytest.mark.parametrize("lang", HESITATIONS, ids=str)
def test_the_hesitations_of_a_language_are_cut(lang):
    sounds = HESITATIONS[lang].split()
    assert without_fillers(HESITATIONS[lang] + " 100", lang) == "100"
    for sound in sounds:        # inside a sentence, each of its own
        assert without_fillers(f"abc, {sound} def", lang) == "abc, def", sound


@pytest.mark.parametrize("lang,text,want", [
    ("en", "Uh, I mean, it was, like, great, you know, really.", "it was, great, really."),
    ("en", "Um, I mean the second one is, actually, good.", "the second one is, good."),
    ("en", "Oh, so um, we go.", "we go."),
    ("de", "Ähm, also, das ist ähm gut.", "das ist gut."),
])
def test_what_only_fills_is_cut_with_the_sound(lang, text, want):
    assert without_fillers(text, lang) == want


def test_captions_hide_the_sounds_of_the_language_only():
    def shown(text, lang):
        words = D.words_from_transcript(heard(text, lang)["segments"][0]["words"],
                                        language=lang)
        an = AudioAnalyzer("none.mp4")
        an._transcription = heard(text, lang)
        an._build_subtitles_from_transcription()
        in_doc = " ".join(w["text"] for w in words if not w.get("hidden"))
        assert " ".join(s.text for s in an._subtitles) == in_doc
        return in_doc
    assert shown("Ah, euh, d'accord.", "fr") == "Ah, d'accord."
    assert shown("Ah, ähm, das Heu.", "de") == "das Heu."
    assert shown("Heu vist la euh casa.", "ca") == "Heu vist la casa."
    assert shown("Das sind 5 mm Papier, mm, genau.", "de") == "Das sind 5 mm Papier, genau."


def test_an_old_document_keeps_its_hidden_sounds():
    def migrated(lang):
        words = [{"id": "w1", "text": "Ah,", "start": 0, "end": 1, "filler": True,
                  "hidden": True}]
        return D.migrate_cut_words(words, lang)[0][0].get("hidden", False)
    assert migrated("de") and not migrated("es")


@pytest.mark.parametrize("lang,sound", [("de", "äh,"), ("fr", "euh,"),
                                        ("fr", "heu,"), ("es", "ah,")])
def test_a_sound_inside_a_command_does_not_break_it(lang, sound):
    words = collect_whisper_words(heard(f"Cleo, {sound} cut.", lang))
    assert [w["word"] for w in words] == ["Cleo,", "cut."]


def test_two_capitals_are_a_name():
    assert _is_vocalisation("Hm,", "de") and not _is_vocalisation("HM", "de")
