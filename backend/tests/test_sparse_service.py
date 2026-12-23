# Tests for the keyword vectors. Calculation only, sample text.
from app.services import sparse_service


# 1. Words are lower case, stop words are left out, a number loses its commas
def test_get_words():
    words = sparse_service.get_words("The Inventories of 32,900.69 and Note 27.")

    assert words == ["inventories", "32900.69", "note", "27"]


# 2. The same word always gives the same number, and it fits into the vector database
def test_word_index_is_stable():
    assert sparse_service.word_index("inventories") == sparse_service.word_index("inventories")
    assert sparse_service.word_index("inventories") != sparse_service.word_index("borrowings")
    # this value must never change: chunks stored yesterday are found with it today
    assert sparse_service.word_index("inventories") == 2643365956
    assert 0 <= sparse_service.word_index("x") < 2**32


# 3. A repeated word counts more, but not three times as much
def test_document_vector():
    indices, values = sparse_service.document_vector("debt debt debt equity")
    weights = dict(zip(indices, values))

    assert indices == sorted(indices)
    assert len(indices) == 2
    debt = weights[sparse_service.word_index("debt")]
    equity = weights[sparse_service.word_index("equity")]
    assert equity < debt < 3 * equity


# 4. The same word weighs less in a long text than in a short one
def test_long_text_weighs_less():
    short = dict(zip(*sparse_service.document_vector("inventories rose")))
    long = dict(zip(*sparse_service.document_vector("inventories rose " + "sample word " * 300)))

    index = sparse_service.word_index("inventories")
    assert long[index] < short[index]


# 5. A question: every word once, written the way the documents are written
def test_query_vector():
    indices, values = sparse_service.query_vector("What were the inventories, 32900.69?")

    assert sparse_service.word_index("inventories") in indices
    assert sparse_service.word_index("32900.69") in indices
    assert values == [1.0] * len(indices)


# 6. Text without real words gives an empty vector
def test_empty_text():
    assert sparse_service.document_vector("") == ([], [])
    assert sparse_service.query_vector("the of and") == ([], [])
