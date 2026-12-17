"""BM25 sparse vectors for the keyword half of hybrid search (ADR-0016). Pure functions, no network.

Qdrant scores a sparse query against a sparse document vector by a dot product. With the collection's
`Modifier.IDF`, Qdrant multiplies each query term by its inverse document frequency, computed on the
server from the collection itself. So:

- a document vector holds, for each term, the BM25 term-frequency part:
  tf * (k1 + 1) / (tf + k1 * (1 - b + b * len / avg_len));
- a query vector holds 1.0 for each distinct term.

Together they give the BM25 score, with IDF always up to date and nothing to store on our side.

Tokens: lowercase words, English stop words removed, alphabetic words stemmed ("invoices" and "invoiced"
match "invoice"). Words with digits are kept as they are ("e04", "2024"). Codes made of several parts
are also kept whole ("msa-2024-0117", "hxp-20", "12.3", "184,000", "iso/iec"), so an exact code outranks
documents that only share one of its parts. Each token becomes a 32-bit index through a stable hash.

Any change here changes the stored vectors: re-index afterwards (python -m rag_application.backend.reindex).
"""

import hashlib
import re
import unicodedata
from collections import Counter
from functools import lru_cache

import snowballstemmer
from qdrant_client.models import SparseVector

from rag_application.config import BM25_AVG_LEN, BM25_B, BM25_K1, BM25_LANGUAGE

ENCODER_VERSION = 1  # bump on any change to tokens or weights; recorded in eval reports

_WORD = re.compile(r"\w+")
_COMPOUND = re.compile(r"\w+(?:[-./,]\w+)+")  # parts joined by - . / , with no space

# A common English stop-word list: words that carry no meaning for retrieval
STOP_WORDS = frozenset(
    """a about above after again against all am an and any are as at be because been before being below
    between both but by can could did do does doing down during each few for from further had has have
    having he her here hers herself him himself his how i if in into is it its itself just me more most
    my myself nor of off on once only or other our ours ourselves out over own same she should so some
    such than that the their theirs them themselves then there these they this those through to too
    under until up very was we were what when where which while who whom why will with would you your
    yours yourself yourselves""".split()
)


@lru_cache(maxsize=1)
def _stemmer():
    return snowballstemmer.stemmer(BM25_LANGUAGE)


def tokenize(text: str) -> list[str]:
    """The terms of a text, in order, with repetitions."""
    text = unicodedata.normalize("NFKC", text).lower()
    stem = _stemmer().stemWord
    tokens = [stem(w) if w.isalpha() else w for w in _WORD.findall(text) if w not in STOP_WORDS]
    tokens += _COMPOUND.findall(text)
    return tokens


def token_index(token: str) -> int:
    """Stable 32-bit index of a term (Python's hash() changes between processes)."""
    return int.from_bytes(hashlib.blake2b(token.encode("utf-8"), digest_size=4).digest(), "big")


def _vector(weights: dict[str, float]) -> SparseVector:
    # Two terms can hash to the same index: their weights are summed, as Qdrant needs unique indices
    by_index: dict[int, float] = {}
    for token, weight in weights.items():
        i = token_index(token)
        by_index[i] = by_index.get(i, 0.0) + weight
    indices = sorted(by_index)
    return SparseVector(indices=indices, values=[by_index[i] for i in indices])


def encode_document(text: str) -> SparseVector:
    """BM25 term-frequency weights of a chunk, to store with it."""
    tf = Counter(tokenize(text))
    length = sum(tf.values())
    norm = BM25_K1 * (1 - BM25_B + BM25_B * length / BM25_AVG_LEN)
    return _vector({t: n * (BM25_K1 + 1) / (n + norm) for t, n in tf.items()})


def encode_query(text: str) -> SparseVector:
    """One unit weight per distinct term of the question; Qdrant applies IDF."""
    return _vector({t: 1.0 for t in tokenize(text)})
