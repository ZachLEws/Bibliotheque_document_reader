"""Local TF-IDF similarity between documents. Nothing leaves the computer."""
# Path from repository root: bureau/similar.py
import math
from collections import Counter

from .paths import norm
from .search import singular

STOPWORDS = set("""
alors apres aussi autre autres aux avant avec avoir bien car ces cette ceux chaque comme comment dans depuis des
deux donc dont elle elles encore entre est etait etre faire fait fois ici ils les leur leurs lui mais meme mes moins
mon nom nos notre nous ont par parce pas peu peut plus pour pourquoi quand que quel quelle quelles quels qui sans
sera ses soit son sont sous sur tes toi ton tous tout toute toutes tres trois une vos votre vous
reponds repondre reponse complete completer ecris ecrire encercle relie date page numero question exercice exercices
the and for with that this from are was were you your our have has not but can will all any
""".split())


def terms(text, canonical):
    for word in norm(text).split():
        if len(word) > 2 and not word.isdigit() and word not in STOPWORDS:
            word = singular(word)
            yield canonical.get(word, word)


class Index:
    def __init__(self, texts, titles, groups=()):
        """texts and titles: {key: string}. Single-word synonyms count as the same word."""
        canonical = {}
        for group in groups:
            single = [singular(norm(t)) for t in group if len(norm(t).split()) == 1]
            for word in single[1:]:
                canonical[word] = single[0]
        counts = {}
        for key, title in titles.items():
            found = Counter(terms(texts.get(key, ""), canonical))
            for word in terms(title, canonical):
                found[word] += 3  # the title says what the document is about
            counts[key] = found
        frequency = Counter(word for found in counts.values() for word in found)
        total = len(counts)
        self.vectors, self.postings = {}, {}
        for key, found in counts.items():
            weights = {w: (1 + math.log(n)) * (math.log((1 + total) / (1 + frequency[w])) + 1) for w, n in found.items()}
            length = math.sqrt(sum(v * v for v in weights.values())) or 1
            self.vectors[key] = {w: v / length for w, v in weights.items()}
            for word, value in self.vectors[key].items():
                self.postings.setdefault(word, []).append((key, value))

    def similar(self, key, limit=12, floor=0.08):
        """[(other key, score from 0 to 1, main shared words)], best first."""
        mine = self.vectors.get(key, {})
        scores = Counter()
        for word, value in mine.items():
            for other, weight in self.postings[word]:
                if other != key:
                    scores[other] += value * weight
        out = []
        for other, score in sorted(scores.items(), key=lambda x: (-x[1], x[0]))[:limit]:
            if score >= floor:
                theirs = self.vectors[other]
                shared = sorted(mine.keys() & theirs.keys(), key=lambda w: (-mine[w] * theirs[w], w))[:4]
                out.append((other, min(score, 1.0), shared))
        return out