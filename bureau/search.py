"""Query syntax (phrases, exclusions, fields, OU) and the synonym dictionary."""
# Path from repository root: bureau/search.py
import json
import os
import re
from itertools import product

from .paths import norm

FIELDS = {"page": "page", "matiere": "subject", "tag": "tag", "etiquette": "tag",
          "groupe": "group", "niveau": "group"}
FILE_NAME = "synonymes.json"
DEFAULT_SYNONYMS = [
    ["addition", "somme", "additionner"],
    ["soustraction", "soustraire"],
    ["multiplication", "multiplier"],
    ["division", "diviser"],
    ["fractions équivalentes", "fractions égales"],
    ["feuille d’exercices", "fiche d’exercices", "cahier d’exercices", "exercisier"],
    ["corrigé", "solutionnaire", "clé de correction"],
    ["évaluation", "examen", "épreuve"],
    ["facture", "reçu", "invoice", "receipt"],
    ["contrat", "entente", "convention"],
    ["garantie", "warranty"],
]

# -, field: and "quoted text" are all optional; « » and curly quotes count as quotes
TOKEN = re.compile(r'(?<!\S)(-)?(?:([^\W\d_]+):)?(?:["“«]([^"”»]*)["”»]?|([^\s"“«]+))|(\S+)')


class Term:
    def __init__(self, text, field=None, quoted=False, negated=False):
        self.words = text.split()
        self.field, self.quoted, self.negated = field, quoted, negated
        self.alternatives = []  # synonyms, each a list of words

    @property
    def text(self):
        return " ".join(self.words)

    @property
    def plain(self):
        return not (self.field or self.quoted or self.negated)


def parse(text):
    """A list of clauses that must all match; the terms of one clause are joined by OU."""
    clauses, join = [], False
    for found in TOKEN.finditer(text):
        minus, prefix, quoted, bare, other = found.groups()
        if other:
            bare = other
        if bare and bare.endswith(":") and norm(bare) in FIELDS:
            continue  # "matiere:" still being typed
        if bare in ("OU", "OR") and not (minus or prefix):
            join = bool(clauses)
            continue
        value = quoted if quoted is not None else bare
        field = FIELDS.get(norm(prefix)) if prefix else None
        if prefix and not field:  # not a known field: ordinary words
            value = f"{prefix} {value}"
        is_quoted = quoted is not None
        if field or is_quoted:
            terms = [Term(norm(value), field, is_quoted, bool(minus))]
        else:
            terms = [Term(w, negated=bool(minus)) for w in norm(value).split()]
        terms = [t for t in terms if t.words]
        for n, term in enumerate(terms):
            if join and n == 0:
                clauses[-1].append(term)
            else:
                clauses.append([term])
        join = False
    return clauses


def take_year(clauses):
    """Remove "3e année" typed as plain words. Returns (other clauses, year or None)."""
    for n in range(len(clauses) - 1):
        if all(len(c) == 1 and c[0].plain for c in clauses[n:n + 2]):
            pair = f"{clauses[n][0].text} {clauses[n + 1][0].text}"
            found = re.fullmatch(r"([1-6]) ?(?:re|ere|er|e|eme) annee", pair)
            if found:
                return clauses[:n] + clauses[n + 2:], found[1]
        if len(clauses[n]) == 1 and clauses[n][0].plain and clauses[n + 1][0].text == "annee":
            found = re.fullmatch(r"([1-6])(?:re|ere|er|e|eme)", clauses[n][0].text)
            if found:
                return clauses[:n] + clauses[n + 2:], found[1]
    return clauses, None


def singular(word):
    return word[:-1] if len(word) > 3 and word[-1] in "sx" else word


def add_synonyms(clauses, groups):
    """Attach synonyms to plain words, joining words that form a longer known term."""
    known = {}
    for group in groups:
        phrases = [norm(t).split() for t in group]
        for phrase in filter(None, phrases):
            key = tuple(map(singular, phrase))
            known.setdefault(key, []).extend(p for p in phrases if p and tuple(map(singular, p)) != key)
    longest = max(map(len, known), default=0)
    out, n = [], 0
    while n < len(clauses):
        for size in range(min(longest, len(clauses) - n), 0, -1):
            span = clauses[n:n + size]
            if not all(len(c) == 1 and c[0].plain for c in span):
                continue
            words = [c[0].text for c in span]
            key = tuple(map(singular, words))
            if key in known:
                term = Term(" ".join(words))
                term.alternatives = known[key]
                out.append([term])
                n += size
                break
        else:
            clause = clauses[n]
            for term in clause:  # synonyms also work on either side of OU
                if term.plain:
                    term.alternatives = known.get(tuple(map(singular, term.words)), [])
            out.append(clause)
            n += 1
    return out


def fts_query(words, exact):
    """FTS5 expression for a phrase. Unless exact, accepts plurals and word beginnings.
    Words come from norm(), so they hold only letters and digits."""
    if exact:
        return '"' + " ".join(words) + '"'
    forms = [{w, singular(w), singular(w) + "s"} if len(w) > 2 else {w} for w in words[:-1]]
    return " OR ".join('"' + " ".join([*start, singular(words[-1])]) + '"*' for start in product(*forms))


def phrase_in(words, text, exact):
    """True if the words follow each other in normalised text."""
    have = text.split()
    if not exact:
        words, have = [singular(w) for w in words], [singular(w) for w in have]
    return any(have[n:n + len(words)] == words for n in range(len(have) - len(words) + 1))


class Synonyms:
    """synonymes.json in the library folder, read again when it changes."""
    def __init__(self, root):
        self.path = root / FILE_NAME
        self.stamp, self.groups, self.error = None, DEFAULT_SYNONYMS, None

    def load(self):
        try:
            if not self.path.exists():
                self.save(DEFAULT_SYNONYMS)
            stamp = self.path.stat().st_mtime_ns
            if stamp != self.stamp:
                self.stamp = stamp
                data = json.loads(self.path.read_text(encoding="utf-8-sig"))["groupes"]
                if not isinstance(data, list) or not all(
                        isinstance(g, list) and all(isinstance(t, str) for t in g) for g in data):
                    raise ValueError("« groupes » doit être une liste de listes de mots")
                self.groups, self.error = data, None
        except (OSError, ValueError, KeyError, TypeError) as error:
            self.error = str(error)  # keep the last good list and never overwrite the file
        return self.groups

    def save(self, groups):
        temp = self.path.with_name(self.path.name + ".tmp")
        temp.write_text(json.dumps({"groupes": groups}, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temp, self.path)
        self.stamp, self.groups, self.error = None, groups, None