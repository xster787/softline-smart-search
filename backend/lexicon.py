"""Catalog-backed cross-script lookup and acronym suggestions."""

from collections import defaultdict
import re

from .ingest import normalize


LATIN = str.maketrans({
    "a": "а", "b": "б", "c": "к", "d": "д", "e": "е", "f": "ф",
    "g": "г", "h": "х", "i": "и", "j": "дж", "k": "к", "l": "л",
    "m": "м", "n": "н", "o": "о", "p": "п", "q": "к", "r": "р",
    "s": "с", "t": "т", "u": "у", "v": "в", "w": "в", "x": "кс",
    "y": "й", "z": "з",
})
DIGRAPHS = {"shch": "щ", "sch": "щ", "sh": "ш", "ch": "ч", "ph": "ф", "zh": "ж", "kh": "х", "ts": "тс"}


CYRILLIC_LOOKALIKES = dict(zip("авекмнорстух", "abekmhopctyx"))
LATIN_LOOKALIKES = {latin: cyrillic for cyrillic, latin in CYRILLIC_LOOKALIKES.items()}


def repair_mixed_script(word: str) -> str:
    latin = [char for char in word if "a" <= char <= "z"]
    cyrillic = [char for char in word if "а" <= char <= "я"]
    if len(latin) > len(cyrillic) == 1 and cyrillic[0] in CYRILLIC_LOOKALIKES:
        return word.replace(cyrillic[0], CYRILLIC_LOOKALIKES[cyrillic[0]])
    if len(cyrillic) > len(latin) == 1 and latin[0] in LATIN_LOOKALIKES:
        return word.replace(latin[0], LATIN_LOOKALIKES[latin[0]])
    return word


def cross_script_key(word: str) -> str:
    if not word.isascii():
        return word
    chunks = re.split(r"(shch|sch|sh|ch|ph|zh|kh|ts)", word)
    return "".join(DIGRAPHS.get(chunk, chunk.translate(LATIN)) for chunk in chunks)


def pronunciation_key(word: str) -> str:
    key = cross_script_key(word).replace("э", "е")
    if key.endswith("д"):
        key = key[:-1] + "т"
    return key


class CatalogLexicon:
    def __init__(self, vocabulary: set[str], vendors: list[tuple[str, int]]):
        self.transliterations: dict[str, set[str]] = defaultdict(set)
        for term in vocabulary:
            if len(term) >= 4 and term.isalpha():
                self.transliterations[pronunciation_key(term)].add(term)

        self.acronyms: dict[str, list[tuple[str, int]]] = defaultdict(list)
        for vendor, count in vendors:
            for word in re.findall(r"(?<!\w)[A-ZА-ЯЁ]{3}(?!\w)", vendor):
                self.acronyms[cross_script_key(normalize(word))].append((vendor, count))

    def transliterate(self, term: str) -> str:
        if len(term) < 4 or not term.isalpha() or term in self.transliterations.get(pronunciation_key(term), ()):
            return term
        options = {
            match for match in self.transliterations.get(pronunciation_key(term), ())
            if match.isascii() != term.isascii()
        }
        return next(iter(options)) if len(options) == 1 else term

    def transliterate_prefix(self, term: str) -> str:
        if len(term) < 4 or not term.isalpha():
            return term
        key = cross_script_key(term).replace("э", "е")
        matches = {
            word for candidate, words in self.transliterations.items()
            if candidate.startswith(key)
            for word in words if word.isascii() != term.isascii()
        }
        return next(iter(matches)) if len(matches) == 1 else term

    def exact_acronym(self, term: str) -> str | None:
        if len(term) != 3 or not term.isalpha():
            return None
        names = {vendor for vendor, _ in self.acronyms.get(cross_script_key(term), ())}
        return next(iter(names)) if len(names) == 1 else None

    def acronym_suggestions(self, query: str) -> list[dict]:
        words = query.split()
        if not words or len(words[0]) != 3 or not words[0].isalpha():
            return []
        term, *qualifiers = words
        key = cross_script_key(term)
        candidates = []
        for acronym, vendors in self.acronyms.items():
            if len(acronym) != len(key):
                continue
            differences = [position for position, (a, b) in enumerate(zip(key, acronym)) if a != b]
            if len(differences) > 1:
                continue
            for vendor, count in vendors:
                if all(word in normalize(vendor).split() for word in qualifiers):
                    cross_script = term.isascii() != vendor.isascii()
                    candidates.append((len(differences), cross_script, -sum(differences), -count, vendor))
        names = list(dict.fromkeys(candidate[-1] for candidate in sorted(candidates)))
        return [{"label": vendor, "query": vendor} for vendor in names[:4]]
