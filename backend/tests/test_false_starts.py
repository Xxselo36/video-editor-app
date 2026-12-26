"""False starts (src/stutter_detection.py) and transcription loops
(src/hallucination_detection.py) are cut only where somebody really starts
again: every language says the same words twice in right sentences."""
from __future__ import annotations

import pytest

from test_right_words import heard, left
from src.hallucination_detection import find_hallucination_cuts
from src.stutter_detection import find_stutter_cuts


def without_stutters(text: str, lang: str | None) -> str:
    tr = heard(text, lang)
    return left(tr, find_stutter_cuts(tr))


NO_FALSE_START = [
    ("es", "Con uno de los mejores equipos y los mejores jugadores."),
    ("es", "En favor de los países víctimas de los efectos del calor."),
    ("de", "In der Stadt, in der ich lebe, ist es laut."),
    ("de", "Es wird besser und besser und bleibt so."),
    ("de", "Wir fliegen nach New York. New York ist groß."),
    ("de", "Wir denken an Hitler, wir denken an Stalin."),
    ("de", "Er isst von Zeit zu Zeit zu Mittag bei uns."),
    ("it", "Si riprende a poco a poco."),
    ("en", "On into the north and into the south."),
    ("en", "It went on and on and on until dawn."),
    ("en", "It goes on, and on, and on, and on."),
    ("de", "Dann weitere, und mehr und mehr und mehr, und fertig."),
    ("en", "We go step by step by step."),
    ("en", "It goes on. And on and on and on."),
    ("en", "The more you learn, the more you want."),
    ("en", "No, no, no, no, that is what a rule is. A rule is good."),
    ("en", "Come on, come on! In the cortex, in the motor cortex."),
    ("en", "The height of the plane, the speed of the plane, all of it."),
    ("en", "Call 0 30 0 30 now."),
    ("en", "If you know, you know. Not in the north, nor in the south."),
    ("en", "I know that, uh, that man."),
    ("es", "El escenario y detrás del escenario."),
    ("fr", "Au cours de la mission de la station spatiale."),
    ("it", "Le Olimpiadi estive che le Olimpiadi invernali."),
    ("pt", "A vida de um homem de um país distante."),
    ("nl", "In het noorden en in het zuiden van het land."),
    ("pl", "Pisał o tym i o tym drugim, dalej i dalej i dalej."),
    ("tr", "Ne söyleyeceğini bilmiyor ve ne söyleyeceğini düşünüyor."),
    ("ru", "Из города в город, из города в деревню."),
    # vowel signs make the word: के / की, का / को
    ("hi", "घर के लोग की लोग का काम को काम है"),
    ("ja", "いろいろな本をますます読む。"),
    ("zh", "我们考虑考虑，研究研究这个。"),
    ("th", "ต่างๆ นานา มากมากมาก"),
]


@pytest.mark.parametrize("lang,text", NO_FALSE_START, ids=lambda v: v[:28])
def test_words_said_twice_in_a_right_sentence_stay(lang, text):
    assert without_stutters(text, lang) == left(heard(text, lang), [])


FALSE_STARTS = [
    ("de", "Es ist ein, es ist ein sehr schönes Thema.", "es ist ein sehr schönes Thema."),
    ("de", "Ich weiß, ich weiß, was du meinst.", "ich weiß, was du meinst."),
    ("de", "Und ich, und ich habe Zeit.", "und ich habe Zeit."),
    ("de", "Was ich sagen ähm was ich sagen wollte.", "was ich sagen wollte."),
    ("de", "Das ist ein guter, das ist ein sehr guter Punkt.", "das ist ein sehr guter Punkt."),
    ("de", "Ich gehe ins, ich gehe in die Schule.", "ich gehe in die Schule."),
    ("de", "Wir gehen in die Sch-, wir gehen in die Schule.", "wir gehen in die Schule."),
    ("de", "Das ist das Proj das ist das Projekt.", "das ist das Projekt."),
    ("de", "Ich wollte heute nach | ich wollte heute zu dir.", "ich wollte heute zu dir."),
    ("de", "Heute zeige ich euch drei. Heute zeige ich euch drei Tricks.",
     "Heute zeige ich euch drei Tricks."),
    ("en", "I was going to, I was going to say something.", "I was going to say something."),
    ("en", "This is the, this is a good one.", "this is a good one."),
    ("en", "We need to... we need to talk.", "we need to talk."),
    # … whatever fills the pause: also what is a word elsewhere or an aside
    ("en", "I was, um, I was going home.", "I was going home."),
    ("en", "So we er so we have two.", "so we have two."),
    ("en", "I think, you know, I think so.", "I think so."),
    ("en", "This is, well, this is new.", "this is new."),
    ("en", "I think we, I think you should.", "I think you should."),
    ("de", "Ich war, eh, ich war da.", "ich war da."),
    ("de", "Das ist, also, das ist neu.", "das ist neu."),
    ("de", "Ich glaube dass, ich glaube ihr kommt.", "ich glaube ihr kommt."),
    ("de", "Und dann, und dann, und dann kam er.", "und dann kam er."),
    ("en", "So and then and then and then he left.", "So and then he left."),
    ("de", "Das ist das ist das Problem.", "das ist das Problem."),
    ("en", "I think, I think I know.", "I think I know."),
    ("en", "Drill a hole and, um, hole and pump it.", "Drill a hole and pump it."),
    ("en", "It works. And there's, and there's, and there's more.",
     "It works. and there's more."),
    ("de", "Und äh, und äh dann kam er.", "und äh dann kam er."),
    ("es", "Y entonces, eh, y entonces me fui.", "y entonces me fui."),
    ("fr", "Je suis allé au, je suis allé à la mer.", "je suis allé à la mer."),
    ("nl", "Dat is een, dat is de beste.", "dat is de beste."),
    ("es", "Lo que quiero, lo que quiero decir es esto.", "lo que quiero decir es esto."),
    ("fr", "Je voudrais, je voudrais vous montrer ça.", "je voudrais vous montrer ça."),
    ("it", "Questo è un, questo è un esempio.", "questo è un esempio."),
    ("pt", "Eu vou, eu vou mostrar isso.", "eu vou mostrar isso."),
    ("nl", "Dit is een, dit is een voorbeeld.", "dit is een voorbeeld."),
    ("pl", "To jest, to jest bardzo ważne.", "to jest bardzo ważne."),
    ("tr", "Bu çok, bu çok güzel bir şey.", "bu çok güzel bir şey."),
    ("ru", "Я хочу, я хочу показать это.", "я хочу показать это."),
    ("hi", "मैं आपको मैं आपको यह दिखाता हूँ", "मैं आपको यह दिखाता हूँ"),
    ("ja", "これはですね、これはですね本です。", "こ れ は で す ね 本 で す。"),
]


@pytest.mark.parametrize("lang,text,want", FALSE_STARTS, ids=lambda v: v[:28])
def test_a_false_start_is_cut(lang, text, want):
    assert without_stutters(text, lang) == want


# ── loops ────────────────────────────────────────────────────────────


def test_a_loop_is_cut_and_a_refrain_is_not():
    def cut(text, lang):
        return find_hallucination_cuts(heard(text, lang))
    assert cut("We grow more and more and more and more and win.", "en") == []
    assert cut("घर का की के को कि सब", "hi") == []
    assert left(heard("Cleo keep. Cleo keep. Cleo keep. Next", "en"),
                cut("Cleo keep. Cleo keep. Cleo keep. Next", "en")) == "Cleo keep. Next"
