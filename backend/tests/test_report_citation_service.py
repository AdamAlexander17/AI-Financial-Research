# Tests for the footnotes of a report. Sample text only: no database, no network, no LLM.
from app.services import report_citation_service
from app.services.report_check_service import Source

FILE = "Calculated by this app from: sample file"
COMPARED = "Calculated by this app from: sample file; compared by this app, not by the LLM"
MARKET = "sample market data, fetched at 2026-12-25 07:52 UTC"

SOURCES = [
    Source("S2", "Share price on 2026-12-24: 115.48 INR", MARKET),
    Source("S8", "Revenue, FY2026 (year ended 2026-03-31): 2,611.59 crore", FILE),
    Source("S24", "Revenue, FY2025 (year ended 2025-03-31): 2,270.14 crore", FILE),
    Source("S83", "Change: Revenue fell from 2,426.77 crore to 2,270.14 crore", COMPARED),
    Source("S96", "Change: Revenue rose from 2,270.14 crore to 2,611.59 crore", COMPARED),
]


def footnotes(texts: dict):
    return report_citation_service.number_citations(texts, SOURCES)


# 1. Repeated marks inside one sentence
def test_the_same_mark_again_in_one_sentence_is_kept_once():
    text = "Revenue rose from 2,270.14 crore [1] in FY2025 [1] to 2,611.59 crore [1] in FY2026 [1]."
    tidy = report_citation_service.drop_repeated_marks(text)
    assert tidy == "Revenue rose from 2,270.14 crore in FY2025 to 2,611.59 crore in FY2026 [1]."


def test_a_different_mark_in_between_keeps_all():
    text = "Revenue rose [1], the price was 115.48 [2] and revenue rose again [1]."
    assert report_citation_service.drop_repeated_marks(text) == text


def test_the_same_mark_in_the_next_sentence_is_kept():
    text = "Revenue rose [1]. It rose from 2,270.14 crore [1]."
    assert report_citation_service.drop_repeated_marks(text) == text


def test_no_space_is_left_in_front_of_a_comma():
    text = "Revenue was 2,270.14 crore [1], in FY2025 [1], as reported."
    tidy = report_citation_service.drop_repeated_marks(text)
    assert tidy == "Revenue was 2,270.14 crore, in FY2025 [1], as reported."


def test_text_without_marks_is_not_changed():
    text = "The company makes springs."
    assert report_citation_service.drop_repeated_marks(text) == text


# 2. Footnotes are numbered by origin, in the order of first use
def test_sources_of_one_origin_share_one_footnote():
    texts = {"financials": "Revenue was 2,270.14 crore in FY2025 [S24] and 2,611.59 crore in FY2026 [S8]."}
    new_texts, citations = footnotes(texts)

    assert new_texts["financials"] == (
        "Revenue was 2,270.14 crore in FY2025 and 2,611.59 crore in FY2026 [1]."
    )
    assert len(citations) == 1
    assert citations[0].number == 1
    assert citations[0].origin == FILE
    # the exact lines stay with the footnote, so every number can be traced
    assert citations[0].lines == [
        "Revenue, FY2025 (year ended 2025-03-31): 2,270.14 crore",
        "Revenue, FY2026 (year ended 2026-03-31): 2,611.59 crore",
    ]


def test_different_origins_get_different_numbers():
    texts = {
        "financials": "Revenue rose [S96] to 2,611.59 crore [S8].",
        "summary": "The share traded at 115.48 [S2]. Revenue was 2,611.59 crore [S8].",
    }
    new_texts, citations = footnotes(texts)

    assert new_texts == {
        # the mark after "rose" stood in the middle of the phrase: it joined the next one
        "financials": "Revenue rose to 2,611.59 crore [1, 2].",
        "summary": "The share traded at 115.48 [3]. Revenue was 2,611.59 crore [2].",
    }
    assert [(c.number, c.origin) for c in citations] == [(1, COMPARED), (2, FILE), (3, MARKET)]


def test_a_real_looking_sentence_becomes_readable():
    # the shape of the text the LLM writes: a tag after every word and number
    texts = {
        "financials": "Revenue fell [S83] to 2,270.14 crore in FY2025 [S24], "
        "then rose [S96] to 2,611.59 crore in FY2026 [S8]."
    }
    new_texts, citations = footnotes(texts)

    assert new_texts["financials"] == (
        "Revenue fell to 2,270.14 crore in FY2025, "
        "then rose to 2,611.59 crore in FY2026 [1, 2]."
    )
    assert len(citations) == 2


def test_several_tags_in_one_place_become_one_bracket():
    texts = {"financials": "Revenue moved [S83][S96] to 2,611.59 crore [S8, S2]."}
    new_texts, citations = footnotes(texts)

    # S83 and S96 share an origin, so one number stands for both
    assert new_texts["financials"] == "Revenue moved to 2,611.59 crore [1, 2, 3]."
    assert citations[0].lines == [
        "Change: Revenue fell from 2,426.77 crore to 2,270.14 crore",
        "Change: Revenue rose from 2,270.14 crore to 2,611.59 crore",
    ]


def test_a_source_line_is_listed_once_however_often_it_is_cited():
    texts = {"summary": "Revenue was 2,611.59 crore [S8]. Again 2,611.59 crore [S8]."}
    new_texts, citations = footnotes(texts)
    assert citations[0].lines == ["Revenue, FY2026 (year ended 2026-03-31): 2,611.59 crore"]


def test_a_source_that_is_not_used_gets_no_footnote():
    new_texts, citations = footnotes({"summary": "Revenue was 2,611.59 crore [S8]."})
    assert [citation.origin for citation in citations] == [FILE]


def test_paragraphs_are_kept_apart():
    new_texts, citations = footnotes({"financials": "First [S8].\n\nSecond [S2]."})
    assert new_texts["financials"] == "First [1].\n\nSecond [2]."


def test_an_empty_section_stays_empty():
    new_texts, citations = footnotes({"peers": ""})
    assert new_texts == {"peers": ""}
    assert citations == []


def test_a_tag_without_a_source_is_not_shown():
    new_texts, citations = footnotes({"summary": "Revenue was 2,611.59 crore [S8] and more [S500]."})
    assert new_texts["summary"] == "Revenue was 2,611.59 crore [1] and more."
    assert len(citations) == 1


# 3. Nothing but tags and spaces may change
def test_words_and_numbers_of_the_text_are_never_changed():
    import re

    text = "Revenue fell [S83] to 2,270.14 crore in FY2025 [S24], then rose [S96] to 2,611.59 crore [S8]."
    new_texts, citations = footnotes({"financials": text})

    def bare(value: str) -> str:
        value = re.sub(r"\[[^\]]*\]", "", value)
        return re.sub(r"\s+", "", value)

    assert bare(new_texts["financials"]) == bare(text)


# 4. A mark in the middle of a phrase joins the next mark of its sentence.
#    Real reports read "was below [3] Fiem Industries Limited's P/E of 21.58 [8]".
def settled(text: str) -> str:
    return report_citation_service.settle_marks(text)


def test_a_mark_after_a_comparing_word_joins_the_next_mark():
    text = "Its P/E of 19.72 [8] was below [3] Fiem Industries Limited's P/E of 21.58 [8]."
    assert settled(text) == "Its P/E of 19.72 [8] was below Fiem Industries Limited's P/E of 21.58 [3, 8]."


def test_a_mark_behind_a_number_stays_where_it_is():
    text = "Revenue was 2,611.59 crore [2] and the share traded at 115.48 INR [1] in FY2026 [2] as reported [2]."
    assert settled(text) == text


def test_a_mark_in_front_of_a_comma_or_a_full_stop_stays():
    text = "The peers were chosen automatically [7], by size [7]."
    assert settled(text) == text


def test_several_marks_in_mid_phrase_all_join_the_next_one():
    text = "It was above [3] the median and below [4] that of a peer, at 21.58 [8]."
    assert settled(text) == "It was above the median and below that of a peer, at 21.58 [3, 4, 8]."


def test_a_mark_never_moves_into_another_sentence():
    text = "It rose [3] over the years. Revenue was 2,611.59 crore [2]."
    # the only mark of the first sentence has no later mark to join: it goes to the end
    # of its own sentence, not into the next one
    assert settled(text) == "It rose over the years [3]. Revenue was 2,611.59 crore [2]."


def test_a_mid_phrase_mark_without_a_later_mark_goes_to_the_end_of_its_sentence():
    text = "The peers were chosen automatically [7] by the app."
    assert settled(text) == "The peers were chosen automatically by the app [7]."
    text = "The figures differ [6] from the peer table. Revenue was 2,611.59 crore [2]."
    assert settled(text) == "The figures differ from the peer table [6]. Revenue was 2,611.59 crore [2]."


def test_a_name_with_full_stops_does_not_end_the_sentence():
    text = "It was below [3] L.G. Balakrishnan & Bros Limited at 21.58 [8]."
    assert settled(text) == "It was below L.G. Balakrishnan & Bros Limited at 21.58 [3, 8]."


def test_settling_changes_only_marks_and_spaces():
    import re

    text = "It was above [3] the median of 24.63 [8], and below [4] a peer at 21.58 [8]. It rose [3] too."

    def bare(value: str) -> str:
        return re.sub(r"\s+", "", re.sub(r"\[[^\]]*\]", "", value))

    assert bare(settled(text)) == bare(text)


# 5. Found by reading real reports: marks were still left in the middle of a phrase
#    ("below [4] HDFC Bank ..."), because the digit of the mark in front was taken for a
#    number of the text
def test_a_mark_after_another_mark_and_a_comparing_word_joins_the_next_mark():
    text = (
        "Its P/E was below ICICI Bank Limited's P/E of 21.69 [3, 4], below [4] HDFC Bank "
        "Limited's P/E of 18.69 [3], below [4] Kotak Mahindra Bank Limited's P/E of 26.64 [3]."
    )
    assert settled(text) == (
        "Its P/E was below ICICI Bank Limited's P/E of 21.69 [3, 4], below HDFC Bank "
        "Limited's P/E of 18.69 [3, 4], below Kotak Mahindra Bank Limited's P/E of 26.64 [3, 4]."
    )


def test_a_mark_behind_the_full_stop_moves_in_front_of_it():
    text = "The note says the statements are in USD. [6]"
    assert settled(text) == "The note says the statements are in USD [6]."
    text = "Ratios are calculated the same way. [7] Its P/E of 19.72 [8] was shown."
    assert settled(text) == "Ratios are calculated the same way [7]. Its P/E of 19.72 [8] was shown."


def test_a_mark_right_behind_a_comparing_word_is_in_mid_phrase_even_after_a_number():
    text = "Its growth of 4.57% [3] was below the median of 7.22%, below [4] HCL Technologies Limited's growth of 11.18% [3]."
    assert settled(text) == (
        "Its growth of 4.57% [3] was below the median of 7.22%, below HCL Technologies Limited's growth of 11.18% [3, 4]."
    )
