"""CER and duration evals of spoken lines (PRD 16.1), with French examples."""

from __future__ import annotations

import pytest

from immerscore.evals.intelligibility import (
    cer,
    duration_ratio,
    expected_seconds,
    levenshtein,
    line_cer,
    normalize_text,
    take_problems,
)

NOUNS = ["Vaulx", "Lorne", "Bastien", "Lise", "Joubert"]


def test_lowercase_punctuation_and_spaces():
    assert normalize_text("  Il pleut,   ce soir !  Elle GRONDE.  ") == "il pleut ce soir elle gronde"


def test_french_apostrophes_and_ellipses():
    straight = normalize_text("L'eau monte… Aujourd'hui...")
    curly = normalize_text("L’eau monte... Aujourd’hui…")
    assert straight == curly == "l eau monte aujourd hui"
    assert normalize_text("Hmm…") == "hmm"


def test_accents_are_kept_and_hyphens_split_words():
    assert normalize_text("Peut-être la mère") == "peut être la mère"
    assert normalize_text("pêcheur") != normalize_text("pecheur")


@pytest.mark.parametrize(
    "text, expected",
    [
        ("3 jours", "trois jours"),
        ("21 marches", "vingt et un marches"),
        ("1172 fois", "mille cent soixante douze fois"),
        ("3,5 km", "trois virgule cinq km"),
        ("le 1er jour", "le premier jour"),
        ("la 1re fois", "la première fois"),
        ("le 3e coup", "le troisième coup"),
        ("22h30", "vingt deux h trente"),
    ],
)
def test_numbers_in_words(text, expected):
    assert normalize_text(text, "fr") == expected


def test_digits_and_words_give_the_same_text():
    assert line_cer("Il pleut depuis 3 jours.", "Il pleut depuis trois jours", "fr") == 0.0


def test_proper_nouns_are_removed_from_both_texts():
    assert normalize_text("Il pleut sur Vaulx.", "fr", NOUNS) == "il pleut sur"
    assert normalize_text("Bastien et Lise.", "fr", NOUNS) == "et"


def test_misspelled_proper_nouns_do_not_count():
    script = "Il pleut depuis trois jours sur Vaulx. Ce soir, la Lorne gronde."
    heard = "il pleut depuis trois jours sur Vaux, ce soir la Lorn gronde"
    assert line_cer(script, heard, "fr", NOUNS) == 0.0
    assert line_cer(script, heard, "fr", []) > 0.0


def test_multi_word_proper_nouns_and_short_names():
    assert normalize_text("La mère Joubert fredonne.", "fr", ["La mère Joubert"]) == "fredonne"
    # Names under 4 letters are only removed when spelled exactly.
    assert normalize_text("Ana et Ane", "fr", ["Ana"]) == "et ane"


def test_cer_values():
    assert cer("abcd", "abcd") == 0.0
    assert cer("abcd", "abed") == 0.25
    assert cer("abcd", "") == 1.0
    assert cer("", "") == 0.0
    assert cer("", "x") == 1.0
    # "jours" -> "heures" is 3 edits over the 27 characters of the normalized script.
    assert line_cer("Il pleut depuis trois jours.", "Il pleut depuis trois heures.") == pytest.approx(3 / 27)


def test_levenshtein():
    assert levenshtein("chat", "chats") == 1
    assert levenshtein("vanne", "panne") == 1
    assert levenshtein("", "abc") == levenshtein("abc", "") == 3
    assert levenshtein("rivière", "riviere") == 1


def test_duration_ratio_uses_14_characters_per_second():
    text = "Je sais pourquoi tu viens."  # 26 characters: 1.857 s expected
    assert expected_seconds(text) == pytest.approx(26 / 14)
    assert duration_ratio(26 / 14, text) == pytest.approx(1.0)
    assert duration_ratio(26 / 14 * 1.5, text) == pytest.approx(1.5)
    assert duration_ratio(1.0, "   ") is None


def test_take_problems_thresholds():
    assert take_problems(0.08, 1.0) == []
    assert take_problems(0.0, 0.6) == take_problems(0.0, 1.7) == []
    assert take_problems(0.081, 1.0) == ["CER 8.1% above 8%"]
    assert take_problems(0.0, 0.59) == ["duration ratio 0.59 outside 0.6..1.7"]
    assert len(take_problems(0.5, 2.0)) == 2
    assert take_problems(None, None) == []


@pytest.mark.parametrize("space", [" ", " ", " "])
def test_french_thousands_groups_are_one_number(space):
    """French writes 1 000 with a space, a no-break space or a narrow no-break space."""
    assert normalize_text(f"Il y a 1{space}000 personnes.", "fr") == "il y a mille personnes"
    assert normalize_text(f"10{space}000 pas", "fr") == "dix mille pas"
    assert normalize_text(f"1{space}000{space}000 de gouttes", "fr") == "un million de gouttes"
    assert line_cer(f"Il y a 1{space}000 personnes.", "Il y a mille personnes.", "fr") == 0.0
    assert line_cer(f"Il y a 1{space}000 personnes.", "Il y a 1000 personnes.", "fr") == 0.0


def test_numbers_that_are_not_thousands_groups_stay_apart():
    assert normalize_text("entre 3 et 4", "fr") == "entre trois et quatre"
    assert normalize_text("06 12 34", "fr") == "six douze trente quatre"
    assert normalize_text("1 00", "fr") == "un zéro"


def test_french_decimals_keep_their_trailing_zero():
    assert normalize_text("2,50 euros", "fr") == "deux virgule cinquante euros"
    assert normalize_text("3,5 km", "fr") == "trois virgule cinq km"
    assert line_cer("Ça coûte 2,50 euros.", "Ça coûte deux virgule cinquante euros.", "fr") == 0.0
