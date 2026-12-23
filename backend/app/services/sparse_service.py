# Turns text into a "sparse vector": the words of the text and how important each one is.
# This is the keyword half of our search (the other half is the embedding, the meaning).
# Keyword search finds exact things that meaning search is weak at:
# a number like 32,900.69, a name, "Note 27".
# Calculation only: no database, no network, no cost.

# 1. Imports
import hashlib
import re
from collections import Counter

# 2. Settings
# The two usual numbers of the BM25 keyword formula.
# K1: how much a word counts when it is repeated (the 5th time adds less than the 2nd).
# B : how much a long text is pushed down (a long text has more words just by being long).
K1 = 1.2
B = 0.75
# the usual length of one of our chunks, in words; texts are compared with this length
AVERAGE_WORDS = 200

# 3. A word is letters and digits. A number keeps its dots and commas: 32,900.69
WORD = re.compile(r"[a-z0-9]+(?:[.,][0-9]+)*")

# 4. Very common words say nothing about what a text is about, so they are left out
STOP_WORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has", "have", "in",
    "is", "it", "its", "of", "on", "or", "that", "the", "to", "was", "were", "which", "with",
}


# 5. The words of a text: lower case, no stop words.
#    A number loses its commas, so "32,900.69" and "32900.69" are the same word.
def get_words(text: str) -> list[str]:
    words = []
    for word in WORD.findall(text.lower()):
        if word[0].isdigit():
            word = word.replace(",", "")
        if word not in STOP_WORDS:
            words.append(word)
    return words


# 6. The number that stands for a word in the vector database.
#    The database wants numbers, not words. The same word must give the same number
#    today, tomorrow and on every computer, so we use a fixed hash (md5).
#    (Python's own hash() changes every time the program starts, so it cannot be used.)
def word_index(word: str) -> int:
    digest = hashlib.md5(word.encode("utf-8")).digest()
    return int.from_bytes(digest[:4], "big")


# 7. The sparse vector of a chunk that we store: (indices, values).
#    The value of a word grows when the word is repeated, but more and more slowly,
#    and it is smaller in a long text. This is the BM25 formula.
#    How rare a word is in all documents (the "IDF" part) is added by Qdrant itself.
def document_vector(text: str) -> tuple[list[int], list[float]]:
    words = get_words(text)
    counts = Counter(word_index(word) for word in words)
    length_factor = 1 - B + B * len(words) / AVERAGE_WORDS

    indices = []
    values = []
    for index, count in sorted(counts.items()):
        indices.append(index)
        values.append(count * (K1 + 1) / (count + K1 * length_factor))
    return indices, values


# 8. The sparse vector of a question: every word of the question counts once
def query_vector(text: str) -> tuple[list[int], list[float]]:
    indices = sorted({word_index(word) for word in get_words(text)})
    return indices, [1.0] * len(indices)