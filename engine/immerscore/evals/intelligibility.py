"""Line intelligibility and duration sanity (PRD 16.1).

- `normalize_text(text, lang, proper_nouns)`: lowercase, numbers in words (`num2words`; "1 000" with a
  space, a no-break space or a narrow no-break space between groups of 3 digits is one number), punctuation
  removed, proper nouns removed, whitespace collapsed. French apostrophes (' and the typographic one)
  and ellipses (... and the single character) become spaces like any punctuation, so "l'eau" and
  "l’eau" compare equal. Accents are kept: "pecheur" is not "pêcheur".
- Proper nouns are names that speech-to-text may misspell. They are removed from both texts. A word
  within one edit of a proper noun of 4 or 5 letters, or two edits of a longer one, is removed too, so
  "Vaux" heard for "Vaulx" does not count as an error. The same rule runs on both texts.
- `cer(reference, hypothesis)`: character Levenshtein distance divided by the reference length.
- `line_cer(script, transcript, lang, proper_nouns)`: both texts normalized, then `cer`.
- `duration_ratio(seconds, text)`: take duration divided by the expected duration, characters / 14.

Thresholds: a take with CER above 8% or a duration ratio outside 0.6 to 1.7 is rejected.

Mix intelligibility (`mix_intelligibility`, a row of `evals/report.py`): the whole mastered segment of
each scene is transcribed in both variants (`evals/transcripts.py`, with a cache), and its CER is
measured against what the segment says: its spoken lines in order, as the variant reads them (plain
character lines start with their plain prefix). The value is the rich CER minus the plain CER, in
points (0.12 - 0.08 is 4 points); 5 points or less passes. The sound design may cost a little
intelligibility, not more. Both texts are normalized like the line CER.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from functools import lru_cache
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .report import EvalContext, EvalItem

MAX_CER = 0.08
MIN_DURATION_RATIO = 0.6
MAX_DURATION_RATIO = 1.7
CHARS_PER_SECOND = 14.0
MAX_MIX_CER_GAP_POINTS = 5.0  # rich segment CER minus plain segment CER, in percentage points

_NUMBER = re.compile(r"(?<!\d)(\d+)(?:[.,](\d+))?(?!\d)")
# French writes 1 000 and 10 000 with a space, a no-break space or a narrow no-break space between groups.
_GROUPED = re.compile(r"(?<!\d)\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?!\d)")
_GROUP_SPACE = re.compile(r"[ \u00a0\u202f]")
_FRENCH_ORDINAL = re.compile(r"(?<!\w)(\d+)(er|re|ère|e|ème|eme)(?!\w)", re.IGNORECASE)
_SPACES = re.compile(r"\s+")


def normalize_text(text: str, lang: str = "fr", proper_nouns: Iterable[str] = ()) -> str:
    """Normalize a script or a transcript before the CER (PRD 16.1)."""
    value = unicodedata.normalize("NFC", text).lower()
    value = _GROUPED.sub(lambda match: _GROUP_SPACE.sub("", match.group(0)), value)  # "1 000" is one number
    value = value.replace("…", " ").replace("\u00a0", " ").replace("\u202f", " ")
    value = _numbers_to_words(value, lang)
    value = _strip_punctuation(value)
    words = value.split()
    words = _remove_proper_nouns(words, [_strip_punctuation(noun.lower()) for noun in proper_nouns])
    return " ".join(words)


def cer(reference: str, hypothesis: str) -> float:
    """Character error rate: Levenshtein distance divided by the reference length."""
    if reference == hypothesis:
        return 0.0
    if not reference:
        return 1.0
    return levenshtein(reference, hypothesis) / len(reference)


def line_cer(script: str, transcript: str, lang: str = "fr", proper_nouns: Iterable[str] = ()) -> float:
    """CER of a transcript against its script, both normalized."""
    nouns = list(proper_nouns)
    return cer(normalize_text(script, lang, nouns), normalize_text(transcript, lang, nouns))


def expected_seconds(text: str) -> float:
    """How long a line should last: its characters at 14 per second."""
    return len(text.strip()) / CHARS_PER_SECOND


def duration_ratio(seconds: float, text: str) -> float | None:
    """Take duration divided by the expected duration. None for an empty text."""
    expected = expected_seconds(text)
    return seconds / expected if expected > 0 else None


def take_problems(cer_value: float | None, ratio: float | None) -> list[str]:
    """Why a take is rejected (empty when it passes). An unmeasured value never rejects a take."""
    problems = []
    if cer_value is not None and cer_value > MAX_CER:
        problems.append(f"CER {cer_value:.1%} above {MAX_CER:.0%}")
    if ratio is not None and not MIN_DURATION_RATIO <= ratio <= MAX_DURATION_RATIO:
        problems.append(f"duration ratio {ratio:.2f} outside {MIN_DURATION_RATIO}..{MAX_DURATION_RATIO}")
    return problems


def levenshtein(a: str, b: str) -> int:
    """Edit distance between two strings (insertions, deletions and substitutions cost 1)."""
    if len(a) < len(b):
        a, b = b, a
    previous = list(range(len(b) + 1))
    for i, char_a in enumerate(a, start=1):
        current = [i]
        for j, char_b in enumerate(b, start=1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (char_a != char_b)))
        previous = current
    return previous[-1]


def _strip_punctuation(text: str) -> str:
    """Every punctuation mark or symbol becomes a space; whitespace is collapsed."""
    chars = [" " if unicodedata.category(char)[0] in "PS" else char for char in text]
    return _SPACES.sub(" ", "".join(chars)).strip()


def _numbers_to_words(text: str, lang: str) -> str:
    """Digits in words: "3" -> "trois", "3,5" -> "trois virgule cinq", "2,50" -> "deux virgule cinquante",
    "1er" -> "premier"."""
    from num2words import num2words

    code = lang.split("-")[0].lower() or "fr"

    def spell(value: float | int, to: str = "cardinal") -> str | None:
        try:
            return num2words(value, lang=code, to=to)
        except (NotImplementedError, OverflowError, ValueError, TypeError):
            return None

    if code == "fr":

        def ordinal(match: re.Match[str]) -> str:
            number, suffix = int(match.group(1)), match.group(2).lower()
            if number == 1 and suffix in ("re", "ère"):
                return " première "
            if number == 1 and suffix == "er":
                return " premier "
            if number > 1 and suffix in ("e", "ème", "eme"):
                return f" {spell(number, 'ordinal') or match.group(0)} "
            return match.group(0)

        text = _FRENCH_ORDINAL.sub(ordinal, text)

    def cardinal(match: re.Match[str]) -> str:
        whole, decimals = match.group(1), match.group(2)
        value: float | int = float(f"{whole}.{decimals}") if decimals else int(whole)
        if decimals and decimals.startswith("0"):  # "3,05": read the decimals digit by digit
            words = [spell(int(whole)), "virgule" if code == "fr" else "point"]
            words += [spell(int(digit)) for digit in decimals]
            return " " + " ".join(word or "" for word in words) + " "
        if decimals and code == "fr":  # "2,50" is "deux virgule cinquante": float() would drop the zero
            words = [spell(int(whole)), "virgule", spell(int(decimals))]
            return " " + " ".join(word or "" for word in words) + " "
        words = spell(value)
        return f" {words} " if words else match.group(0)

    return _NUMBER.sub(cardinal, text)


def _remove_proper_nouns(words: list[str], nouns: list[str]) -> list[str]:
    """Drop proper nouns (and near misspellings of one-word nouns) from a list of words."""
    phrases = [noun.split() for noun in nouns if len(noun.split()) > 1]
    singles = [noun for noun in nouns if noun and len(noun.split()) == 1]
    for phrase in sorted(phrases, key=len, reverse=True):
        words = _drop_phrase(words, phrase)
    return [word for word in words if not any(_near(word, noun) for noun in singles)]


def _drop_phrase(words: list[str], phrase: list[str]) -> list[str]:
    result: list[str] = []
    index = 0
    while index < len(words):
        if words[index : index + len(phrase)] == phrase:
            index += len(phrase)
            continue
        result.append(words[index])
        index += 1
    return result


@lru_cache(maxsize=8192)
def _near(word: str, noun: str) -> bool:
    """The same word, or a likely misspelling of a name (1 edit up to 5 letters, 2 above, none under 4)."""
    if word == noun:
        return True
    if len(noun) < 4:
        return False
    allowed = 1 if len(noun) <= 5 else 2
    if abs(len(word) - len(noun)) > allowed:
        return False
    return levenshtein(word, noun) <= allowed


# Mix intelligibility (PRD 16.1) ---------------------------------------------------------------------------------


def segment_script(plan: Any, scene: Any, variant: str) -> str | None:
    """What a mastered segment says: its spoken lines in order, as `variant` reads them (plain prefixes in
    plain). None when the plan lacks a line of the scene; an empty text when the scene has no spoken line."""
    texts = []
    for line in scene.lines:
        asset = plan.asset(variant, f"{scene.id}:{line.index}")
        if asset is None:
            return None
        texts.append((asset.text or "").strip())
    return " ".join(text for text in texts if text)


def mix_intelligibility(context: EvalContext) -> list[EvalItem]:
    """One item per scene mixed in both variants: rich segment CER minus plain segment CER, in points."""
    from ..score.model import Scene
    from .report import EvalItem, EvalSkipped

    segments = context.segment_audio()
    if not segments:
        return []
    items = []
    for scene in context.story.nodes.values():
        pair = {variant: segments.get((scene.id, variant)) for variant in ("plain", "rich")}
        if not isinstance(scene, Scene) or pair["plain"] is None or pair["rich"] is None:
            continue
        scripts = {variant: segment_script(context.plan, scene, variant) for variant in pair}
        if not scripts["plain"] or not scripts["rich"]:
            continue  # no spoken line: nothing to understand
        if context.transcriber is None:
            raise EvalSkipped("no transcription engine was given to the evals")
        rates: dict[str, float] = {}
        problems = []
        for variant, segment in pair.items():
            try:
                heard = context.transcriber.transcribe(segment, scripts[variant])
            except EvalSkipped:
                raise
            except Exception as exc:  # noqa: BLE001 (a model library can raise anything)
                problems.append(f"{variant}: transcription failed: {str(exc).strip() or type(exc).__name__}")
                continue
            rates[variant] = line_cer(scripts[variant], heard, context.plan.lang, context.plan.proper_nouns)
        if len(rates) < 2:
            items.append(EvalItem(scene.id, None, None, "; ".join(problems)))
            continue
        gap = (rates["rich"] - rates["plain"]) * 100.0
        detail = f"plain CER {rates['plain']:.1%}, rich CER {rates['rich']:.1%}"
        items.append(EvalItem(scene.id, gap, gap <= MAX_MIX_CER_GAP_POINTS, detail))
    return items
