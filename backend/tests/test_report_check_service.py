# Tests for the number check of the report writer.
# Sample sources only: no database, no network and no LLM.
from decimal import Decimal

from app.services import report_check_service
from app.services.report_check_service import Source


# 1. Sample sources (test data), the way the report writer will give them to the LLM
def sample_sources():
    return [
        Source("S1", "Revenue, year ended 2026-03-31: 2,270.12 crore", "sample file"),
        Source("S2", "Revenue growth, year ended 2026-03-31: 12.50%", "sample file"),
        Source("S3", "52 week high: 131.5, low: 68.57", "sample market data"),
        Source("S4", "Net margin, year ended 2026-03-31: -3.20%", "sample file"),
    ]


# 2. Helper: the problems of one text, as (number, reason) pairs
def problems_of(text: str) -> list[tuple[str, str]]:
    problems = report_check_service.check_text(text, sample_sources())
    return [(problem.number, problem.reason) for problem in problems]


NOT_FOUND = "not found in the cited sources"
NO_TAG = "no source tag after this number"
NO_SOURCE = "this source tag does not exist"


# 3. Finding numbers
def test_a_date_stays_one_piece():
    found = report_check_service.find_numbers("Year ended 2026-03-31, revenue 2,270.12")
    assert found == ["2026-03-31", "2,270.12"]


def test_numbers_inside_words_are_found():
    assert report_check_service.find_numbers("FY2026 and Q4") == ["2026", "4"]


def test_a_full_stop_after_a_number_is_not_part_of_it():
    assert report_check_service.find_numbers("It was 12.5. Then 7.") == ["12.5", "7"]


# a comma inside a number belongs to it, a comma behind it does not
def test_a_comma_after_a_number_is_not_part_of_it():
    assert report_check_service.find_numbers("It was 7, then 2,270.14, in FY2025, and 1,000,") == [
        "7", "2,270.14", "2025", "1,000",
    ]
    assert report_check_service.numbers_in_order("in FY2025, and 12") == [(5, "2025"), (15, "12")]
    assert report_check_service.is_year(report_check_service.find_numbers("in FY2025, and")[0])


def test_text_without_numbers_gives_nothing():
    assert report_check_service.find_numbers("The company makes leaf springs.") == []


# 4. Comparing numbers
def test_commas_and_trailing_zeros_do_not_matter():
    first = report_check_service.number_key("2,270.120")
    second = report_check_service.number_key("2270.12")
    assert first == second == Decimal("2270.12")


def test_a_date_is_compared_as_written():
    assert report_check_service.number_key("2026-03-31") == "2026-03-31"


def test_a_source_allows_its_numbers_and_the_year_of_its_date():
    keys = report_check_service.allowed_keys(sample_sources()[0])
    assert keys == {"2026-03-31", Decimal("2026"), Decimal("2270.12")}


# 5. Cutting the text
def test_empty_lines_are_not_paragraphs():
    assert report_check_service.split_paragraphs("First.\n\n  Second.  \n") == ["First.", "Second."]


def test_a_paragraph_is_cut_at_every_group_of_tags():
    claims = report_check_service.split_claims("Revenue 10 [S1] and profit 2 [S2, S3]. End")
    assert claims == [
        ("Revenue 10 ", ["S1"]),
        (" and profit 2 ", ["S2", "S3"]),
        (". End", []),
    ]


def test_tags_next_to_each_other_are_one_group():
    for joined in ["[S1][S2]", "[S1] [S2]", "[S1], [S2]", "[S1] and [S2]", "[S1,S2]"]:
        claims = report_check_service.split_claims(f"Revenue 10 {joined}.")
        assert claims[0] == ("Revenue 10 ", ["S1", "S2"]), joined


# 6. The check: text that must pass
def test_numbers_copied_from_the_cited_sources_pass():
    text = "Revenue rose 12.5% [S2] to 2,270.12 crore in FY2026 [S1]."
    assert problems_of(text) == []


def test_two_sources_for_one_claim_pass():
    assert problems_of("Revenue was 2270.120 crore, up 12.50% [S1][S2].") == []


def test_a_date_from_the_source_passes():
    assert problems_of("In the year ended 2026-03-31 revenue was 2,270.12 crore [S1].") == []


def test_a_minus_sign_is_not_compared():
    # the source says -3.20%, the writer may say "a loss margin of 3.2%"
    assert problems_of("The net margin was a negative 3.2% [S4].") == []


def test_text_without_numbers_passes_without_a_tag():
    assert problems_of("The company makes springs for trucks.") == []


def test_empty_text_has_no_problems():
    assert problems_of("") == []


# 7. The check: text that must be refused
def test_a_rounded_number_is_refused():
    assert problems_of("Revenue was 2,270 crore [S1].") == [("2,270", NOT_FOUND)]


def test_an_invented_number_is_refused():
    assert problems_of("Revenue was 9,999 crore [S1].") == [("9,999", NOT_FOUND)]


def test_a_number_without_a_tag_is_refused():
    assert problems_of("Revenue was 2,270.12 crore.") == [("2,270.12", NO_TAG)]


def test_a_number_after_the_last_tag_is_refused():
    text = "Revenue was 2,270.12 crore [S1] and growth was 12.5%."
    assert problems_of(text) == [("12.5", NO_TAG)]


def test_a_tag_that_was_never_given_is_refused():
    text = "Revenue was 2,270.12 crore [S9]."
    assert problems_of(text) == [("S9", NO_SOURCE), ("2,270.12", NOT_FOUND)]


def test_an_unknown_tag_is_refused_even_without_a_number():
    assert problems_of("The company is the market leader [S9].") == [("S9", NO_SOURCE)]


def test_a_number_must_be_in_its_own_source_not_in_another_one():
    # 12.5 is in S2, but this claim cites S1 only
    text = "Growth was 12.5% [S1] and the high was 131.5 [S3]."
    assert problems_of(text) == [("12.5", NOT_FOUND)]


def test_a_date_that_is_not_in_the_source_is_refused():
    assert problems_of("In the year ended 2025-03-31 [S1].") == [("2025-03-31", NOT_FOUND)]


def test_a_short_year_is_refused():
    # the source allows 2026, not 26
    assert problems_of("Revenue in FY26 was 2,270.12 crore [S1].") == [("26", NOT_FOUND)]


def test_a_tag_in_round_brackets_does_not_count():
    # (S1) is not a tag, so the number has no source and the 1 is read as a number
    assert problems_of("Revenue was 2,270.12 crore (S1).") == [("2,270.12", NO_TAG), ("1", NO_TAG)]


# 8. The paragraph number is kept, so the report writer knows what to remove
def test_the_problem_names_its_paragraph():
    text = "The company makes springs.\n\nRevenue was 99 crore [S1].\nThe high was 131.5 [S3]."
    problems = report_check_service.check_text(text, sample_sources())
    assert len(problems) == 1
    assert problems[0].paragraph == 1
    assert problems[0].number == "99"


# ---------------------------------------------------------------------------
# The length check and the comparison check
# ---------------------------------------------------------------------------

COMPARE_SOURCES = [
    Source(
        "S1",
        "Change: Revenue rose from 2,270.14 crore in FY2025 (year ended 2025-03-31) "
        "to 2,611.59 crore in FY2026 (year ended 2026-03-31)",
        "sample",
    ),
    Source(
        "S2",
        "Change: Revenue fell from 2,426.77 crore in FY2024 (year ended 2024-03-31) "
        "to 2,270.14 crore in FY2025 (year ended 2025-03-31)",
        "sample",
    ),
    Source("S3", "Comparison: P/E of Sample Springs Limited, 19.94, is below the peer median of 24.89", "sample"),
    Source(
        "S4",
        "Order by P/E, highest first: Peer Two Limited 34.82; Peer Three, Inc. 30.86; "
        "Sample Springs Limited 19.94; Peer One Limited 14.90",
        "sample",
    ),
    Source("S5", "Peer median, P/E: 24.89", "sample"),
    Source("S6", "Comparison: P/E of Sample Springs Limited, 19.94, is below that of Peer Three, Inc., 30.86", "sample"),
    Source("S7", "Change: ROE did not change from 20.14% in FY2025 (year ended 2025-03-31) to 20.14% in FY2026 (year ended 2026-03-31)", "sample"),
]


def compare_problems(text: str) -> list[tuple[str, str]]:
    problems = report_check_service.check_comparisons(text, COMPARE_SOURCES)
    return [(problem.number, problem.reason) for problem in problems]


NO_LINE = report_check_service.NO_COMPARE_LINE
OTHER_DIRECTION = report_check_service.OTHER_DIRECTION
NO_ORDER = report_check_service.NO_ORDER_LINE
NOT_THERE = report_check_service.NOT_AT_THAT_END


# 9. Length
def test_tags_are_not_counted_as_words():
    assert report_check_service.count_words("Revenue was 10 [S1] and 20 [S2, S3].") == 6


def test_a_text_inside_the_limit_passes():
    assert report_check_service.check_length("one two three four five", 5) == []


def test_a_little_over_the_limit_is_let_through():
    # 10% slack: 11 words pass a limit of 10
    assert report_check_service.check_length(" ".join(["word"] * 11), 10) == []


def test_a_long_text_is_a_problem_of_the_whole_text():
    problems = report_check_service.check_length(" ".join(["word"] * 12), 10)
    assert len(problems) == 1
    assert problems[0].paragraph == report_check_service.WHOLE_TEXT
    assert problems[0].number == "12 words"
    assert problems[0].reason == "too long: the limit is 10 words"


# 10. Finding the comparing words
def test_comparing_words_are_found_with_their_kind():
    found = report_check_service.find_compare_words(
        "Revenue ROSE, margins declined, debt was unchanged, returns improved, "
        "the highest and the lowest."
    )
    assert found == [
        ("rose", "up"),
        ("declined", "down"),
        ("unchanged", "same"),
        ("improved", "other"),
        ("highest", "top"),
        ("lowest", "bottom"),
    ]


def test_labels_are_not_comparing_words():
    # "growth", "52 week high" and "before exceptional items" are names, not comparisons
    text = "Revenue growth was 15.04%, near the 52 week high, with ROCE before exceptional items."
    assert report_check_service.find_compare_words(text) == []


# 11. What a comparison line says
def test_a_change_line_says_its_direction():
    assert report_check_service.line_says(COMPARE_SOURCES[0]) == {"up"}
    assert report_check_service.line_says(COMPARE_SOURCES[1]) == {"down"}
    assert report_check_service.line_says(COMPARE_SOURCES[6]) == {"same"}
    assert report_check_service.line_says(COMPARE_SOURCES[2]) == {"down"}


def test_a_plain_fact_line_says_nothing():
    assert report_check_service.line_says(COMPARE_SOURCES[4]) == set()
    # an Order line is not a direction either
    assert report_check_service.line_says(COMPARE_SOURCES[3]) == set()


def test_an_order_line_is_read_with_names_that_hold_a_comma():
    entries = report_check_service.order_entries(COMPARE_SOURCES[3])
    assert entries == [
        ("Peer Two Limited", Decimal("34.82")),
        ("Peer Three, Inc.", Decimal("30.86")),
        ("Sample Springs Limited", Decimal("19.94")),
        ("Peer One Limited", Decimal("14.90")),
    ]


# 12. Comparisons that must pass
def test_a_change_with_its_line_passes():
    text = "Revenue fell to 2,270.14 crore in FY2025 [S2], then rose to 2,611.59 crore in FY2026 [S1]."
    assert compare_problems(text) == []


def test_a_comparison_with_its_line_passes():
    assert compare_problems("The P/E of 19.94 was below the peer median of 24.89 [S3].") == []
    assert compare_problems("The P/E of 19.94 was lower than that of Peer Three at 30.86 [S6].") == []


def test_unchanged_with_its_line_passes():
    assert compare_problems("ROE was unchanged at 20.14% [S7].") == []


def test_a_word_without_a_direction_needs_only_a_comparison_line():
    assert compare_problems("Revenue improved in FY2026 [S1].") == []


def test_highest_and_lowest_with_the_order_line_pass():
    text = "Peer Two had the highest P/E at 34.82 [S4] and Peer One the lowest at 14.90 [S4]."
    assert compare_problems(text) == []


def test_text_without_comparing_words_passes():
    assert compare_problems("The P/E was 19.94 [S3] and the peer median was 24.89 [S5].") == []


# 13. Comparisons that must be refused
def test_the_wrong_direction_is_refused():
    # the first real report said exactly this: both numbers right, the comparison wrong
    assert compare_problems("The P/E of 19.94 was above the peer median of 24.89 [S3].") == [
        ("above", OTHER_DIRECTION)
    ]
    assert compare_problems("The P/E of 19.94 was higher than Peer Three at 30.86 [S6].") == [
        ("higher", OTHER_DIRECTION)
    ]
    assert compare_problems("Revenue rose to 2,270.14 crore in FY2025 [S2].") == [
        ("rose", OTHER_DIRECTION)
    ]


def test_a_comparison_that_cites_only_plain_facts_is_refused():
    assert compare_problems("The P/E of 19.94 was below the peer median of 24.89 [S5].") == [
        ("below", NO_LINE)
    ]


def test_a_comparison_without_any_tag_is_refused():
    assert compare_problems("Margins improved over the years.") == [("improved", NO_LINE)]


def test_an_order_line_does_not_back_higher_or_lower():
    assert compare_problems("The P/E of 19.94 was lower than 30.86 [S4].") == [("lower", NO_LINE)]


def test_words_of_two_directions_in_front_of_one_tag_are_refused():
    # nobody can tell which line backs which word, so each word needs its own tag
    two = report_check_service.TWO_DIRECTIONS
    assert compare_problems("EBITDA followed a rise and fall pattern [S1].") == [
        ("rise", two), ("fall", two)
    ]
    assert compare_problems("EBITDA followed a rise and fall pattern [S1][S2].") == [
        ("rise", two), ("fall", two)
    ]
    # the real Apple report wrote this shape: right there, but it could not be checked
    text = "The P/E of 19.94 was above that of Peer One but below the peer median [S3][S6]."
    assert compare_problems(text) == [("above", two), ("below", two)]


def test_each_direction_with_its_own_tag_passes():
    text = "Revenue fell [S2] in FY2025 and then rose [S1] in FY2026."
    assert compare_problems(text) == []


def test_every_cited_line_must_say_the_direction():
    # S1 says rose, S2 says fell: "rose" in front of both is refused
    assert compare_problems("Revenue rose in both years [S1][S2].") == [("rose", OTHER_DIRECTION)]
    # two lines that both say "below"
    assert compare_problems("The P/E was below the median and below Peer Three [S3][S6].") == []


def test_highest_for_a_company_that_is_not_first_is_refused():
    assert compare_problems("Sample Springs had the highest P/E at 19.94 [S4].") == [
        ("highest", NOT_THERE)
    ]
    assert compare_problems("Peer Two had the lowest P/E at 34.82 [S4].") == [("lowest", NOT_THERE)]


def test_highest_without_its_number_is_refused():
    # the check goes by the number: company names can share a word
    assert compare_problems("Peer Two had the highest P/E [S4].") == [("highest", NOT_THERE)]


def test_highest_without_an_order_line_is_refused():
    assert compare_problems("ROE was the highest in FY2026 [S1].") == [("highest", NO_ORDER)]


def test_the_comparison_problem_names_its_paragraph():
    text = "The company makes springs.\n\nThe P/E was above the median [S3]."
    problems = report_check_service.check_comparisons(text, COMPARE_SOURCES)
    assert [problem.paragraph for problem in problems] == [1]


# ---------------------------------------------------------------------------
# The name check and the advice check
# ---------------------------------------------------------------------------
YEAR = "FY2026 (year ended 2026-03-31)"
NAME_SOURCES = [
    Source("S8", f"Revenue, {YEAR}: 2,611.59 crore", "sample", "revenue"),
    Source("S10", f"Net income, {YEAR}: 230.98 crore", "sample", "net_income"),
    Source("S12", f"Revenue growth, {YEAR}: 15.04%", "sample", "revenue_growth_pct"),
    Source("S13", f"EBITDA margin, {YEAR}: 15.17%", "sample", "ebitda_margin_pct"),
    Source("S21", "Change: EBITDA margin rose from 13.45% to 15.17%", "sample", "ebitda_margin_pct"),
    Source("S22", "Change: Net margin rose from 7.94% to 8.84%", "sample", "net_margin_pct"),
    Source("S76", f"P/E, L.G. Balakrishnan & Bros Limited (LGB.NS), {YEAR}: 14.90", "sample", "pe",
           "L.G. Balakrishnan & Bros Limited"),
    Source("S83", f"P/E, Peer Two Limited (PEER2.NS), {YEAR}: 30.86", "sample", "pe", "Peer Two Limited"),
    Source("S110", "Peer median, P/E: 24.89", "sample", "pe", "median"),
    Source("S111", f"P/E, Sample Springs Limited (SAMPLE.NS), {YEAR}: 19.94", "sample", "pe"),
    Source("S66", "Note: the file says 149.74 crore of debt", "sample"),
]


def name_problems(text: str) -> list[tuple[str, str]]:
    problems = report_check_service.check_names(text, NAME_SOURCES)
    return [(problem.number, problem.reason) for problem in problems]


def about(name: str) -> str:
    return f"this source is about {name}, but the sentence does not name it"


# 14. Every item of the report has names, and every name finds itself
def test_every_item_of_the_material_has_names():
    from app.services import report_material_service

    items = [field for label, field, kind in report_material_service.YEAR_ITEMS]
    items += [field for label, field, kind in report_material_service.PEER_ITEMS]
    items += ["share_price", "week52_high", "week52_low", "trailing_pe", "eps"]
    for item in items:
        assert item in report_check_service.ITEM_NAMES, item


def test_the_label_of_every_item_is_one_of_its_names():
    from app.services import report_material_service

    labels = report_material_service.YEAR_ITEMS + report_material_service.PEER_ITEMS
    for label, field, kind in labels:
        assert report_check_service.ITEM_PATTERNS[field].search(label), label


def test_similar_items_do_not_answer_to_each_others_names():
    patterns = report_check_service.ITEM_PATTERNS
    assert not patterns["revenue"].search("Revenue growth was strong")
    assert not patterns["ebitda"].search("The EBITDA margin was wide")
    assert not patterns["net_income"].search("The net profit margin was thin")
    assert not patterns["roce_pct"].search("ROCE before exceptional items")
    assert patterns["roce_pct"].search("reported-profit ROCE")
    assert patterns["pe"].search("a P/E of 19.94")
    assert not patterns["roe_pct"].search("heroes")


# 15. Sentences and years
def test_a_name_with_full_stops_does_not_end_the_sentence():
    paragraph = "Shares of L.G. Balakrishnan trade at 14.90. The median is 24.89."
    assert report_check_service.sentence_around(paragraph, 10) == (
        "Shares of L.G. Balakrishnan trade at 14.90"
    )
    assert report_check_service.sentence_around(paragraph, 50) == "The median is 24.89."


def test_what_counts_as_a_year():
    assert report_check_service.is_year("2026")
    assert report_check_service.is_year("2026-03-31")
    assert not report_check_service.is_year("2,026")
    assert not report_check_service.is_year("19.94")
    assert not report_check_service.is_year("5000")


# 16. Names that must pass
def test_a_number_named_as_its_source_passes():
    assert name_problems("Revenue was 2,611.59 crore in FY2026 [S8].") == []
    assert name_problems("Net profit was 230.98 crore [S10].") == []
    assert name_problems("Revenue grew 15.04% [S12] to 2,611.59 crore [S8].") == []


def test_two_items_named_together_pass():
    assert name_problems("EBITDA and net margins rose [S21][S22] in FY2026 [S13].") == []


def test_a_peer_named_by_the_first_word_of_its_name_passes():
    text = (
        "Its P/E was 19.94 [S111], while Peer Two traded at a P/E of 30.86 [S83] "
        "and LG Balakrishnan at 14.90 [S76]. The peer median P/E is 24.89 [S110]."
    )
    assert name_problems(text) == []


def test_a_tag_after_a_name_or_a_year_alone_is_not_checked():
    # no figure and no comparing word in front of these tags
    assert name_problems("The peers are L.G. Balakrishnan [S76] and Peer Two [S83].") == []
    assert name_problems("In FY2026 [S83] the group changed.") == []


def test_a_source_without_an_item_is_not_checked():
    assert name_problems("Debt was 149.74 crore [S66].") == []


# 17. Names that must be refused
def test_the_right_number_under_the_wrong_name_is_refused():
    # the number is the revenue, the sentence calls it net profit
    assert name_problems("Net profit was 2,611.59 crore in FY2026 [S8].") == [
        ("[S8]", about("Revenue"))
    ]
    # revenue growth is not revenue
    assert name_problems("Revenue growth was 2,611.59 crore [S8].") == [("[S8]", about("Revenue"))]


def test_a_change_line_cited_for_another_item_is_refused():
    assert name_problems("Net margin rose [S21] in FY2026.") == [("[S21]", about("EBITDA margin"))]


def test_an_item_that_is_not_named_at_all_is_refused():
    assert name_problems("Margins rose [S21][S22].") == [
        ("[S21]", about("EBITDA margin")),
        ("[S22]", about("Net margin")),
    ]


def test_the_number_of_one_peer_under_the_name_of_another_is_refused():
    assert name_problems("Sample Springs has a P/E of 30.86 [S83].") == [
        ("[S83]", about("Peer Two Limited"))
    ]


def test_the_median_must_be_called_the_median():
    assert name_problems("The usual P/E is 24.89 [S110].") == [("[S110]", about("the peer median"))]


def test_the_name_must_be_in_the_same_sentence():
    text = "Revenue is discussed here. Net profit was 2,611.59 crore [S8]."
    assert name_problems(text) == [("[S8]", about("Revenue"))]


# 18. Advice
def advice_words(text: str) -> list[str]:
    return [problem.number for problem in report_check_service.check_advice(text)]


def test_saying_that_the_grid_is_not_a_price_target_is_allowed():
    assert advice_words("The grid is arithmetic, not a price target and not investment advice.") == []
    assert advice_words("There is no price target in this report.") == []


def test_words_of_advice_are_refused():
    assert advice_words("This implies a price target of 150 and 20% upside.") == ["price target", "upside"]
    assert advice_words("The stock looks undervalued; we recommend it.") == ["undervalued", "recommend"]
    assert advice_words("Investors should buy below the target price.") == ["should buy", "target price"]


def test_plain_description_is_not_advice():
    text = "The company sells springs, and buyers of trucks hold stock for the season."
    assert advice_words(text) == []


def test_the_advice_problem_names_its_paragraph():
    problems = report_check_service.check_advice("Fine.\n\nThe stock is overvalued.")
    assert [(problem.paragraph, problem.number) for problem in problems] == [(1, "overvalued")]


# ---------------------------------------------------------------------------
# Tighter name check, the Order line and the year check
# ---------------------------------------------------------------------------

# 19. Two items in one sentence: each number must stand under its own name
def test_two_numbers_swapped_inside_one_sentence_are_refused():
    text = "Revenue was 230.98 crore [S10], and net profit was 2,611.59 crore [S8]."
    assert name_problems(text) == [
        ("[S10]", about("Net income")),
        ("[S8]", about("Revenue")),
    ]


def test_two_numbers_under_their_own_names_pass():
    text = "Revenue was 2,611.59 crore [S8], and net profit was 230.98 crore [S10]."
    assert name_problems(text) == []


def test_a_claim_without_a_name_takes_it_from_its_sentence():
    # the second claim names no item, so the sentence decides
    text = "EBITDA margin was 15.17% [S13] after it rose [S21] in FY2026."
    assert name_problems(text) == []
    # "grew" is an everyday word: it does not make the claim one about growth
    assert name_problems("Net profit stood at 230.98 crore [S10] as revenue grew 15.04% [S12].") == []


def test_only_the_sentence_of_the_claim_counts():
    # "Revenue" stands in the sentence before, the claim itself says net profit
    text = "Revenue matters most here. Net profit was 2,611.59 crore [S8]."
    assert name_problems(text) == [("[S8]", about("Revenue"))]


# 20. The word a company is known by
def test_common_words_are_not_the_name_of_a_company():
    assert report_check_service.name_word("The Ramco Cements Limited") == "ramco"
    assert report_check_service.name_word("Bank of Baroda") == "baroda"
    assert report_check_service.name_word("L.G. Balakrishnan & Bros Limited") == "lg"
    assert report_check_service.name_word("The Bank") == "the"
    assert report_check_service.name_word("") == ""


def test_the_word_bank_does_not_name_a_bank():
    sources = [Source("S1", f"P/E, Bank of Baroda (BOB.NS), {YEAR}: 6.50", "sample", "pe", "Bank of Baroda")]
    wrong = report_check_service.check_names("The bank has a P/E of 6.50 [S1].", sources)
    assert [problem.reason for problem in wrong] == [about("Bank of Baroda")]
    assert report_check_service.check_names("Bank of Baroda has a P/E of 6.50 [S1].", sources) == []


# 21. "highest" and "lowest": the peer at that end of the Order line must be named
ORDER_SOURCES = NAME_SOURCES + [
    Source(
        "S120",
        "Order by P/E, highest first: Peer Two Limited 30.86; Sample Springs Limited 19.94; "
        "L.G. Balakrishnan & Bros Limited 14.90",
        "sample",
        "pe",
    ),
]


def order_problems(text: str) -> list[tuple[str, str]]:
    problems = report_check_service.check_names(text, ORDER_SOURCES)
    return [(problem.number, problem.reason) for problem in problems]


def test_the_peer_at_the_end_of_the_order_must_be_named():
    at_the_end = "the cited Order line has {} at that end, but the sentence does not name it"
    assert order_problems("Peer Two has the highest P/E, 30.86 [S120].") == []
    assert order_problems("LG Balakrishnan has the lowest P/E, 14.90 [S120].") == []
    # the number is right, the company is not
    assert order_problems("Sample Springs has the highest P/E, 30.86 [S120].") == [
        ("[S120]", at_the_end.format("Peer Two Limited"))
    ]
    assert order_problems("Its P/E of 14.90 is the lowest [S120].") == [
        ("[S120]", at_the_end.format("L.G. Balakrishnan & Bros Limited"))
    ]


def test_the_company_itself_at_the_end_needs_no_name():
    sources = NAME_SOURCES + [
        Source("S121", "Order by P/E, highest first: Sample Springs Limited 19.94; "
               "Peer Two Limited 12.00", "sample", "pe"),
    ]
    problems = report_check_service.check_names("Its P/E of 19.94 is the highest [S121].", sources)
    assert problems == []


# 22. The year check
YEAR_SOURCES = [
    Source("S8", "Revenue, FY2026 (year ended 2026-03-31): 2,611.59 crore", "sample", "revenue"),
    Source("S24", "Revenue, FY2025 (year ended 2025-03-31): 2,270.14 crore", "sample", "revenue"),
    Source("S67", "Change: Revenue rose from 2,270.14 crore in FY2025 to 2,611.59 crore in FY2026",
           "sample", "revenue"),
    Source("S5", "Market cap: 4,620.05 crore", "sample", "market_cap"),
]


def year_problems(text: str) -> list[str]:
    return [problem.number for problem in report_check_service.check_years(text, YEAR_SOURCES)]


def test_the_years_a_text_speaks_of():
    assert report_check_service.years_in("FY2026 (year ended 2026-03-31): 2,611.59") == {2026}
    assert report_check_service.years_in("from FY2025 to FY2026") == {2025, 2026}
    assert report_check_service.years_in("2,026 crore and 19.94") == set()


def test_a_number_with_the_year_of_its_source_passes():
    assert year_problems("In FY2026 [S8], revenue was 2,611.59 crore [S8].") == []
    assert year_problems("Revenue was 2,611.59 crore [S8].") == []
    assert year_problems("Revenue for the year ended 2026-03-31 was 2,611.59 crore [S8].") == []


def test_a_number_given_for_another_year_is_refused():
    # both tags exist and both hold what is written, but not in the same line
    assert year_problems("In FY2025 [S24], revenue was 2,611.59 crore [S8].") == ["2,611.59"]
    assert year_problems("In FY2025 revenue was 2,611.59 crore [S8][S24].") == ["2,611.59"]
    problems = report_check_service.check_years("FY2025 [S24] revenue: 2,611.59 crore [S8].", YEAR_SOURCES)
    assert problems[0].reason == report_check_service.WRONG_YEAR


def test_a_sentence_about_two_years_passes():
    text = (
        "Revenue rose [S67] from 2,270.14 crore [S24] in FY2025 [S24] "
        "to 2,611.59 crore [S8] in FY2026 [S8]."
    )
    assert year_problems(text) == []


def test_a_source_without_a_year_fits_any_year():
    assert year_problems("In FY2026 [S8] the market cap was 4,620.05 crore [S5].") == []


def test_the_year_of_another_sentence_does_not_count():
    text = "FY2025 [S24] was a weak year. Revenue was 2,611.59 crore [S8]."
    assert year_problems(text) == []


def test_a_number_that_no_source_holds_is_left_to_the_number_check():
    assert year_problems("In FY2025 [S24], revenue was 999.99 crore [S8].") == []


# 23. A sentence that names nothing goes on about the sentence in front
def test_the_sentence_in_front_is_found():
    paragraph = "One is here [S1]. Two is there [S2]. Three."
    assert report_check_service.sentence_before(paragraph, 5) == ""
    assert report_check_service.sentence_before(paragraph, 25) == "One is here [S1]"
    assert report_check_service.sentence_before(paragraph, 40) == "Two is there [S2]"


def test_it_takes_the_item_of_the_sentence_in_front():
    # the real State Bank report wrote this, and it is right
    text = "Net income was 230.98 crore [S10]. It stood at 230.98 crore [S10] in FY2026."
    assert name_problems(text) == []
    # "it" after a sentence about another item is still refused
    text = "Revenue was 2,611.59 crore [S8]. It stood at 230.98 crore [S10]."
    assert name_problems(text) == [("[S10]", about("Net income"))]


def test_a_sentence_with_its_own_item_does_not_look_back():
    text = "Revenue was 2,611.59 crore [S8]. Net profit was 2,611.59 crore [S8]."
    assert name_problems(text) == [("[S8]", about("Revenue"))]


def test_its_takes_the_peer_of_the_sentence_in_front():
    text = "Peer Two trades at a P/E of 30.86 [S83]. Its P/E of 30.86 [S83] is the widest."
    assert name_problems(text) == []
    # another peer is named in the sentence itself: no looking back
    text = "Peer Two is a peer. LG Balakrishnan has a P/E of 30.86 [S83]."
    assert name_problems(text) == [("[S83]", about("Peer Two Limited"))]


# 24. "price target" with a word that says no. The real Jamna report wrote
#     "these are not price targets" and was sent back for it: a false alarm.
def test_every_way_of_saying_not_a_price_target_is_allowed():
    assert advice_words("These values are not price targets.") == []
    assert advice_words("The grid is arithmetic and is not intended as a price target.") == []
    assert advice_words("It is arithmetic rather than a price target.") == []
    assert advice_words("Neither value is a target price.") == []
    assert advice_words("The grid gives values, never price targets.") == []


def test_a_price_target_without_a_no_in_front_is_refused():
    assert advice_words("Our price target is 150.") == ["price target"]
    assert advice_words("The price targets are 150 and 160.") == ["price targets"]
    # the "not" belongs to something far in front, not to the price target
    text = "This is not a forecast of sales; in the bull case the price target is 150."
    assert advice_words(text) == ["price target"]


# ---------------------------------------------------------------------------
# The word check: numbers in words, and words that hide a calculation
# ---------------------------------------------------------------------------

# 25. Helper: the words the check refuses, in reading order
def refused_words(text: str) -> list[str]:
    return [problem.number for problem in report_check_service.check_words(text)]


# 26. A word that stands for a calculation is refused. These three sentences passed
#     every other check before this one was written.
def test_a_multiple_in_words_is_refused():
    # "nearly" is refused as well since the check of describing words (section 39)
    assert refused_words("Net income nearly doubled to 210.50 crore in FY2026 [S8].") == ["nearly", "doubled"]
    assert refused_words("Net income was about twice the level of a year ago.") == ["twice"]
    assert refused_words("Revenue tripled and then grew threefold, a 3-fold rise.") == [
        "tripled", "threefold", "3-fold",
    ]
    assert refused_words("The company shows double-digit margins.") == ["double"]


def test_a_share_in_words_is_refused():
    assert refused_words("Net income was roughly half of revenue.") == ["roughly", "half"]
    assert refused_words("Debt was halved; one-third came from exports.") == ["halved", "one-third"]
    assert refused_words("About a third of sales and three quarters of profit.") == [
        "a third of", "three quarters of",
    ]


# 27. A number written in words is refused: the number check cannot see it
def test_a_number_in_words_is_refused():
    assert refused_words("Revenue was about three thousand crore.") == ["three thousand crore"]
    assert refused_words("Margins rose by two percentage points.") == ["two percentage points"]
    assert refused_words("Debt fell by several hundred crore.") == ["several hundred crore"]
    assert refused_words("Growth was about ten percent.") == ["ten percent"]
    assert refused_words("The company earns thousands of crore.") == ["thousands of"]


# 28. Plain writing is left alone: counts of things, digits with their unit, times of the year
def test_plain_writing_is_not_refused():
    assert refused_words("The two sets of estimates cover three scenarios over four years.") == []
    assert refused_words("Revenue was 2,611.59 crore [S8] and 391,035.00 million [S9].") == []
    assert refused_words("P/E is 19.77 times [S3] and debtor days were 11.05 days [S4].") == []
    assert refused_words("The half-year results are not part of this report.") == []
    assert refused_words("Growth was 15.04% [S2], above the peer median [S7].") == []


def test_the_word_problem_names_its_paragraph_and_its_reason():
    problems = report_check_service.check_words("Fine.\n\nProfit doubled to five hundred crore.")
    assert [(problem.paragraph, problem.number) for problem in problems] == [
        (1, "doubled"), (1, "five hundred crore"),
    ]
    assert problems[0].reason == report_check_service.HIDDEN_MATH
    assert problems[1].reason == report_check_service.NUMBER_IN_WORDS


# 29. A judgement about a number that no source line makes
def test_a_share_or_a_zero_judged_in_words_is_refused():
    assert refused_words("Most of the profit came in FY2026.") == ["most of"]
    assert refused_words("The majority of peers and the bulk of revenue.") == ["majority", "bulk of"]
    assert refused_words("The company is debt-free.") == ["debt-free"]
    assert refused_words("It has no debt and zero borrowings.") == ["no debt", "zero borrowings"]


def test_the_most_recent_year_and_the_halves_of_a_year_are_plain_writing():
    assert refused_words("The most recent year is FY2026.") == []
    assert refused_words("Sales in the first half and in the second half are not shown.") == []
    assert refused_words("Market data has no debt figure and no borrowings data for this year.") == []


# ---------------------------------------------------------------------------
# Wider word check, names that are not words, and the source check
# ---------------------------------------------------------------------------

# 30. Direction words that were not on the list: "revenue surged" passed every check
def direction_problems(text: str) -> list[tuple[str, str]]:
    sources = [Source("S8", "Revenue, FY2026 (year ended 2026-03-31): 2,611.59 crore", "sample", "revenue")]
    found = report_check_service.check_comparisons(text, sources)
    return [(problem.number, problem.reason) for problem in found]


def test_more_direction_words_need_a_comparison_line():
    no_line = report_check_service.NO_COMPARE_LINE
    assert direction_problems("Revenue surged to 2,611.59 crore [S8].") == [("surged", no_line)]
    assert direction_problems("Revenue plunged to 2,611.59 crore [S8].") == [("plunged", no_line)]
    assert direction_problems("Revenue growth slowed [S8].") == [("slowed", no_line)]
    assert direction_problems("Revenue was in line with last year [S8].") == [("in line with", no_line)]
    assert direction_problems("Revenue was volatile [S8].") == [("volatile", no_line)]
    assert direction_problems("The share trades at a discount [S8].") == [("discount", no_line)]


def test_best_and_worst_need_an_order_line():
    no_order = report_check_service.NO_ORDER_LINE
    assert direction_problems("Its margin is the best of the group [S8].") == [("best", no_order)]
    assert direction_problems("Its margin is the worst of the group [S8].") == [("worst", no_order)]


# 31. Words that judge the size of a number
def test_a_judgement_about_size_is_refused():
    assert refused_words("Revenue growth was strong and margins were healthy.") == ["strong", "healthy"]
    assert refused_words("Debt fell sharply and is now negligible.") == ["sharply", "negligible"]
    assert refused_words("A large part of the profit is recent.") == ["large"]
    assert refused_words("The P/E is well above the median and the share looks cheap.") == ["well above", "cheap"]
    problem = report_check_service.check_words("Growth was modest.")[0]
    assert problem.reason == report_check_service.SIZE_JUDGED


def test_stronger_and_smaller_are_left_to_the_comparison_check():
    # they compare two numbers, so they need a comparison line; the word check is not for them
    assert refused_words("Margins were stronger and debt was smaller.") == []


# 32. Reasons and looks into the future
def test_a_reason_that_no_source_gives_is_refused():
    assert refused_words("Revenue rose due to demand and was driven by exports.") == ["due to", "driven by"]
    assert refused_words("The fall was because of costs.") == ["because of"]
    problem = report_check_service.check_words("It rose thanks to exports.")[0]
    assert problem.reason == report_check_service.REASON_GIVEN


def test_a_look_into_the_future_is_refused():
    assert refused_words("Revenue is expected to grow and margins are likely to hold.") == [
        "is expected to", "are likely to",
    ]
    assert refused_words("The outlook is the same going forward.") == ["outlook", "going forward"]
    problem = report_check_service.check_words("Margins should improve.")[0]
    assert problem.reason == report_check_service.FUTURE_SAID


def test_estimates_are_not_a_look_into_the_future():
    text = "The base case estimate for FY2027 assumes revenue growth of 15.04% [S213]."
    assert refused_words(text) == []


# 33. A word that a source line of the section uses itself may be repeated
def test_a_word_from_a_source_line_is_allowed():
    note = Source("S19", "Note: Days payable are not shown because of the way a bank works; the "
                  "estimates are rough and a large part of them rests on few years.", "note")
    text = "Days payable are not shown because of the way a bank works, and a large part rests on few years [S19]."
    assert report_check_service.check_words(text, [note]) == []
    # without that line the same words are refused
    assert [problem.number for problem in report_check_service.check_words(text)] == ["because of", "large"]


# 34. Names are not words
def named_sources():
    return [
        Source(
            "S1", "Company: Solid Half Price Stores Limited (SHPS.NS), sector: Consumer Cyclical, "
            "industry: Home Improvement Retail, currency: INR", "sample",
            names=("Solid Half Price Stores Limited", "Consumer Cyclical", "Home Improvement Retail"),
        ),
        Source("S5", "P/E, Peak Resorts Limited (PEAK.NS), FY2026 (year ended 2026-03-31): 12.00",
               "sample", "pe", "Peak Resorts Limited"),
        Source("S6", "P/E, peer median: 14.00", "sample", "pe", "median"),
    ]


def test_the_names_we_know():
    names = report_check_service.known_names(named_sources())
    assert "Peak Resorts Limited" in names
    assert "Home Improvement Retail" in names
    # the name without its last word, as it is often written
    assert "Peak Resorts" in names
    assert "Solid Half Price Stores" in names
    assert "median" not in names
    # the longest first
    assert names == sorted(names, key=len, reverse=True)


def test_hiding_a_name_keeps_the_length_of_the_text():
    text = "Peak Resorts Limited is a peer."
    hidden = report_check_service.hide_names(text, named_sources())
    assert hidden == "#################### is a peer."
    assert len(hidden) == len(text)


def test_a_word_inside_a_name_is_not_a_comparing_word():
    sources = named_sources()
    text = "The P/E of Peak Resorts Limited is 12.00 [S5]."
    assert report_check_service.check_comparisons(text, sources) == []
    text = "The company is in the home improvement retail industry [S1]."
    assert report_check_service.check_comparisons(text, sources) == []
    # the same words outside a name are still checked
    found = report_check_service.check_comparisons("Margins reached a peak [S5].", sources)
    assert [problem.number for problem in found] == ["peak"]


def test_a_word_inside_a_name_is_not_a_judgement():
    sources = named_sources()
    text = "Solid Half Price Stores Limited is in the Consumer Cyclical sector [S1]."
    assert report_check_service.check_words(text, sources) == []
    assert report_check_service.check_words("Solid Half Price Stores reported [S1].", sources) == []
    found = report_check_service.check_words("Its growth was solid [S1].", sources)
    assert [problem.number for problem in found] == ["solid"]


# 35. The source check: a sentence about a financial item must cite a source line
def unsourced(text: str, sources=()) -> list[str]:
    return [problem.number for problem in report_check_service.check_sourced(text, sources)]


def test_a_sentence_about_an_item_without_a_tag_is_refused():
    assert unsourced("Margins have been under pressure.") == ['"Margins have been under pressure."']
    assert unsourced("Revenue and margin figures are not provided.") == ['"Revenue and margin figures are not ..."']
    text = "The company carries very little debt compared with its equity base today."
    assert unsourced(text) == ['"The company carries very little debt ..."']
    problem = report_check_service.check_sourced("Net income keeps growing.")[0]
    assert problem.reason == report_check_service.UNSOURCED


def test_a_sentence_with_a_tag_or_without_an_item_passes_the_source_check():
    assert unsourced("Revenue was 2,611.59 crore [S8].") == []
    assert unsourced("These are estimates calculated from history, not facts.") == []
    assert unsourced("The sets are presented separately, not averaged.") == []
    assert unsourced("The peers were chosen automatically by the app.") == []


def test_only_the_sentence_without_a_tag_is_refused():
    text = "Revenue was 2,611.59 crore [S8]. Profit is under pressure. The share traded at 115.48 [S2]."
    assert unsourced(text) == ['"Profit is under pressure."']


def test_the_source_problem_names_its_paragraph():
    problems = report_check_service.check_sourced("Fine words only.\n\nEBITDA looks thin.")
    assert [problem.paragraph for problem in problems] == [1]


def test_an_item_word_inside_a_name_does_not_count():
    sources = [
        Source("S5", "P/E, Revenue Holdings Inc. (REV), FY2026: 12.00", "sample", "pe", "Revenue Holdings Inc."),
    ]
    assert unsourced("Revenue Holdings Inc. is one of the peers.", sources) == []
    # and the full stop of "Inc." does not cut the sentence in two
    text = "The P/E of Revenue Holdings Inc. Is 12.00 [S5]."
    assert unsourced(text, sources) == []


# 36. More words that judge or predict, found by trying sentences against the checks
def test_more_judging_words_are_refused():
    assert refused_words("Debt is manageable [S1].") == ["manageable"]
    assert refused_words("The share looks attractive at this level [S1].") == ["attractive"]
    assert refused_words("Revenue is dominated by one segment [S1].") == ["dominated"]
    assert refused_words("Cash generation is good [S1].") == ["good"]
    assert refused_words("The company enjoys pricing power [S1].") == ["pricing power"]


def test_more_words_about_the_future_are_refused():
    assert refused_words("Profit will rise next year [S1].") == ["will rise"]
    assert refused_words("Management gave guidance for the year [S1].") == ["guidance"]


def test_a_judging_word_inside_another_word_is_not_refused():
    # "goods" is not "good"
    assert refused_words("Cost of goods sold was 12.5 crore [S1].") == []


# 37. "because" alone gives a reason too, not only "because of". A note of ours may say it.
def test_because_alone_is_a_reason():
    assert refused_words("Margins fell because costs went up [S1].") == ["because"]
    assert refused_words("It fell because of costs [S1].") == ["because of"]
    note = Source("S1", "EPS is not multiplied by a P/E, because that would mix two currencies.", "This app")
    text = "No grid is shown, because that would mix two currencies [S1]."
    assert report_check_service.check_words(text, [note]) == []


# 38. Found by the eval on Infosys: our note gives the reason with "so", the LLM said
#     the same with "because", and the draft was sent back for nothing
def test_because_is_allowed_when_the_cited_line_gives_the_reason():
    note = Source(
        "S183",
        "Note: The statements of this company are in another currency than its share price, "
        "so estimated EPS is not multiplied by a P/E and there is no grid.",
        "This app",
    )
    revenue = Source("S8", "Revenue, FY2026 (year ended 2026-03-31): 2,611.59 crore", "Yahoo", "revenue")
    sources = [note, revenue]
    text = "There is no grid because the statements and the share price are in different currencies [S183]."
    assert report_check_service.check_words(text, sources) == []
    # the cited line must be the one that gives a reason
    text = "Revenue was 2,611.59 crore because demand went up [S8]."
    assert [problem.number for problem in report_check_service.check_words(text, sources)] == ["because"]
    # and only the sentence that cites it is let through
    text = "There is no grid [S183]. Revenue was 2,611.59 crore because demand went up [S8]."
    assert [problem.number for problem in report_check_service.check_words(text, sources)] == ["because"]


# 39. Describing words in the places where a judgement is made. A list of bad words is
#     never complete: "tolerable", "nicely", "enviable" were on no list and passed.
#     In these places only a plain word, a word of the cited line or a name may stand.
def test_an_unknown_word_after_is_or_was_is_refused():
    assert refused_words("Debt is tolerable [S1].") == ["tolerable"]
    assert refused_words("The balance sheet looks pristine [S1].") == ["pristine"]
    assert refused_words("Leverage remains very benign [S1].") == ["benign"]
    problem = report_check_service.check_words("Debt is tolerable [S1].")[0]
    assert problem.reason == report_check_service.DESCRIBED


def test_an_unknown_word_after_a_word_of_change_is_refused():
    assert refused_words("Revenue rose nicely [S1] to 12 crore [S2].") == ["nicely"]
    assert refused_words("Net margin fell [S9] abruptly [S1].") == ["abruptly"]


def test_an_unknown_describing_word_in_front_of_a_financial_word_is_refused():
    assert refused_words("It reported enviable margins of 15.17% [S1].") == ["enviable"]
    assert refused_words("The company shows lofty returns [S1].") == ["lofty"]


def test_an_unknown_word_ending_in_ly_is_refused():
    assert refused_words("The company grew handsomely [S1].") == ["handsomely"]
    assert refused_words("Revenue was approximately 2,611.59 crore [S1].") == ["approximately"]


def test_plain_writing_passes_the_check_of_describing_words():
    assert refused_words("Revenue rose [S96] from 2,325.32 crore [S53] to 2,426.77 crore [S40].") == []
    assert refused_words("The grid is arithmetic and not a price target.") == []
    assert refused_words("These are estimates calculated from history, not facts.") == []
    assert refused_words("The peers were chosen automatically by the app, and are listed separately.") == []
    assert refused_words("The peer-based set uses peer revenue growth [S5].") == []
    assert refused_words("Its P/E of 19.72 [S8] is below the peer median of 24.63 [S9].") == []
    # a name is not looked at, and neither is a verb in front of a financial word
    assert refused_words("Microsoft is Apple's peer [S3]. The table puts revenue at 12 crore [S4].") == []


def test_a_word_is_allowed_only_in_a_sentence_that_cites_the_line_which_says_it():
    high = Source("S3", "52 week high: 135.40 INR", "Yahoo", "week52_high")
    pe = Source("S5", "P/E: 19.72", "Yahoo", "pe")
    note = Source("S9", "Note: EBITDA and ROCE are not meaningful for a bank.", "Note written by this app")
    sources = [high, pe, note]

    def found(text: str) -> list[str]:
        return [problem.number for problem in report_check_service.check_words(text, sources)]

    # the line of the 52 week high says "high": its own sentence may say it too
    assert found("The share stood at its 52 week high of 135.40 INR [S3].") == []
    assert found("EBITDA and ROCE are not meaningful for a bank [S9].") == []
    # another sentence may not borrow a word from a line it does not cite
    assert found("The valuation is punchy [S5].") == ["punchy"]
    note_with_word = Source("S7", "Note: the data is punchy.", "Note written by this app")
    text = "The valuation is punchy [S5]."
    assert [p.number for p in report_check_service.check_words(text, sources + [note_with_word])] == ["punchy"]
    text = "The data is punchy [S7]."
    assert report_check_service.check_words(text, sources + [note_with_word]) == []


def test_a_word_refused_by_a_list_is_not_reported_twice():
    # "strongly" stands after a word of change and ends in -ly, and it is on the list
    assert refused_words("Revenue grew strongly [S1].") == ["strongly"]


def test_a_company_may_be_described_with_the_words_of_its_own_line():
    company = Source(
        "S1",
        "Company: Sun Pharmaceutical Industries Limited (SUNPHARMA.NS), sector: Healthcare, "
        "industry: Drug Manufacturers - Specialty & Generic, currency: INR",
        "Yahoo",
        names=("Sun Pharmaceutical Industries Limited", "Healthcare", "Drug Manufacturers - Specialty & Generic"),
    )
    text = "Sun Pharmaceutical Industries Limited is a drug manufacturer in the healthcare sector [S1]."
    assert report_check_service.check_words(text, [company]) == []
    # without the citation the word has no line behind it
    text = "Sun Pharmaceutical Industries Limited is a drug manufacturer."
    assert [problem.number for problem in report_check_service.check_words(text, [company])] == ["drug"]


# 40. "therefore" gives a reason like "because" (found in a real report of the eval)
def test_therefore_is_a_reason_unless_the_cited_line_gives_it():
    assert refused_words("Margins therefore fell [S1].")[0] == "therefore"
    note = Source("S5", "Note: The file counts acceptances as debt, so the ratio differs from the peer table.", "This app")
    text = "The debt to equity ratio therefore differs from the peer table [S5]."
    assert "therefore" not in [problem.number for problem in report_check_service.check_words(text, [note])]


# 41. Found by the eval: "consequently" was let through as a reason the cited note gives,
#     and then refused all the same as an unknown word ending in -ly
def test_a_reason_word_the_cited_line_backs_is_not_refused_as_a_describing_word():
    note = Source("S6", "Note: The file counts acceptances as debt, so the ratio differs from the peer table.", "This app")
    text = "Consequently the ratio differs; the debt to equity ratio consequently differs from the peer table [S6]."
    assert report_check_service.check_words(text, [note]) == []
    # without such a line it is refused once, as a reason
    found = report_check_service.check_words("The ratio consequently differs [S6].", [Source("S6", "Debt: 10 crore", "Yahoo")])
    assert [(problem.number, problem.reason) for problem in found] == [("consequently", report_check_service.REASON_GIVEN)]


# 42. Two years swapped inside one sentence. Any year of the sentence used to be enough,
#     so this passed: each number stands with the year of the other.
def year_sources():
    return [
        Source("S8", "Revenue, FY2026 (year ended 2026-03-31): 2,611.59 crore", "Yahoo", "revenue"),
        Source("S24", "Revenue, FY2025 (year ended 2025-03-31): 2,270.14 crore", "Yahoo", "revenue"),
        Source(
            "S72",
            "Change: Revenue rose from 2,270.14 crore in FY2025 (year ended 2025-03-31) "
            "to 2,611.59 crore in FY2026 (year ended 2026-03-31)",
            "This app",
            "revenue",
        ),
        Source("S5", "Market cap: 4,577.64 crore", "Yahoo", "market_cap"),
    ]


def wrong_years(text: str) -> list[str]:
    return [problem.number for problem in report_check_service.check_years(text, year_sources())]


def test_two_years_swapped_in_one_sentence_are_refused():
    text = "Revenue was 2,611.59 crore in FY2025 [S8] and 2,270.14 crore in FY2026 [S24]."
    assert wrong_years(text) == ["2,611.59", "2,270.14"]
    # the same with the tag between the number and its year
    text = "Revenue was 2,611.59 crore [S8] in FY2025 [S24] and 2,270.14 crore [S24] in FY2026 [S8]."
    assert wrong_years(text) == ["2,611.59", "2,270.14"]


def test_two_years_swapped_through_a_change_line_are_refused():
    text = "Revenue rose [S72] from 2,611.59 crore in FY2025 [S72] to 2,270.14 crore in FY2026 [S72]."
    assert wrong_years(text) == ["2,611.59", "2,270.14"]


def test_the_right_years_pass_in_every_way_of_writing():
    assert wrong_years("Revenue was 2,270.14 crore in FY2025 [S24] and 2,611.59 crore in FY2026 [S8].") == []
    assert wrong_years("Revenue rose [S72] from 2,270.14 crore in FY2025 [S72] to 2,611.59 crore in FY2026 [S72].") == []
    # the year in front, for several numbers
    assert wrong_years("In FY2026, revenue was 2,611.59 crore [S8] and the market cap 4,577.64 crore [S5].") == []
    # a range of two years behind the number
    assert wrong_years("Revenue rose to 2,611.59 crore from FY2025 to FY2026 [S72].") == []
    # two years named first, the numbers after them
    assert wrong_years("Between FY2025 and FY2026 revenue rose from 2,270.14 crore to 2,611.59 crore [S72].") == []


# 43. Whose number is it? Both owners are named and the line holds both numbers, but each
#     number stands with the wrong owner. No other check saw this.
def owner_sources():
    company = Source(
        "S1", "Company: Jamna Auto Industries Limited (JAMNAAUTO.NS), sector: Consumer Cyclical", "Yahoo",
        names=("Jamna Auto Industries Limited", "Consumer Cyclical"),
    )
    return [
        company,
        Source("S7", "P/E: 19.76", "Yahoo", "pe"),
        Source("S30", "Fiem Industries Limited: P/E 21.58", "Yahoo", "pe", "Fiem Industries Limited"),
        Source(
            "S150",
            "Comparison: P/E of Jamna Auto Industries Limited, 19.76, is below the peer median of 24.70",
            "This app", "pe", "median",
        ),
        Source(
            "S151",
            "Comparison: P/E of Jamna Auto Industries Limited, 19.76, is below that of Fiem Industries Limited, 21.58",
            "This app", "pe", "Fiem Industries Limited",
        ),
        Source(
            "S160",
            "Order by P/E, highest first: Fiem Industries Limited 21.58; Jamna Auto Industries Limited 19.76",
            "This app", "pe",
        ),
    ]


def wrong_owners(text: str) -> list[str]:
    return [problem.number for problem in report_check_service.check_owners(text, owner_sources())]


def test_the_numbers_of_the_company_and_the_median_swapped_are_refused():
    text = "Its P/E of 24.70 [S150] is below the peer median P/E of 19.76 [S150]."
    assert wrong_owners(text) == ["24.70", "19.76"]
    problem = report_check_service.check_owners(text, owner_sources())[0]
    # the reason says what is wrong and how to put it right
    assert problem.reason == (
        "the cited source gives this number for the peer median, "
        "but the sentence gives it to the company itself; "
        "put each owner right in front of its own number: the number of the company first, "
        "then the words peer median or the name of the peer in front of the other number"
    )


def test_the_own_number_under_the_name_of_a_peer_is_refused():
    text = "Fiem Industries Limited's P/E of 19.76 [S7] is shown in the table."
    assert wrong_owners(text) == ["19.76"]
    text = "Fiem Industries Limited's P/E of 19.76 [S151] is the higher one."
    assert wrong_owners(text) == ["19.76"]
    text = "The highest P/E is that of Jamna Auto Industries Limited, 21.58 [S160]."
    assert wrong_owners(text) == ["21.58"]


def test_every_number_with_its_own_owner_passes():
    text = (
        "Jamna Auto Industries Limited's P/E of 19.76 [S7] is below the peer median P/E of 24.70 [S150] "
        "and below Fiem Industries Limited's P/E of 21.58 [S151]. Its P/E of 19.76 [S150] is the lower one. "
        "The company's P/E is 19.76 [S160], and Fiem Industries Limited's P/E is 21.58 [S160]."
    )
    assert wrong_owners(text) == []


def test_an_unclear_owner_is_not_judged():
    # "its" after the name of a peer can mean either company
    assert wrong_owners("Compared with Fiem Industries Limited, its P/E was 19.76 [S7].") == []
    # no owner named at all in front of the number
    assert wrong_owners("The P/E was 19.76 [S7].") == []


def test_the_name_check_runs_the_owner_check_too():
    text = "Its P/E of 24.70 [S150] is below the peer median P/E of 19.76 [S150]."
    found = [problem.number for problem in report_check_service.check_names(text, owner_sources())]
    assert "24.70" in found and "19.76" in found


def test_without_the_company_line_the_owner_check_does_nothing():
    sources = owner_sources()[1:]
    text = "Its P/E of 24.70 [S150] is below the peer median P/E of 19.76 [S150]."
    assert report_check_service.check_owners(text, sources) == []


# 44. "attributes ... to" gives a reason; fine when the cited note gives it (real report)
def test_attributes_is_a_reason_unless_the_cited_line_gives_it():
    note = Source("S6", "Note: The file counts acceptances as debt, so the ratio differs from the peer table.", "This app")
    text = "It attributes the difference to supplier's acceptances [S6]."
    assert report_check_service.check_words(text, [note]) == []
    assert refused_words("The company attributes the growth to exports [S1].") == ["attributes"]


# 39. Found by the eval on Jamna Auto (30 Dec 2026): "HEROMOTORS.NS was not included
#     because it had no data" was sent back for its "because". That is what our own code
#     does, so the line about these peers gives the reason itself, and the sentence passes.
def test_because_is_allowed_for_a_peer_without_data():
    from app.services.report_material_service import PEERS_WITHOUT_DATA

    line = Source("S158", PEERS_WITHOUT_DATA + "GONE.NS", "This app")
    text = "GONE.NS was not included because it had no data [S158]."

    assert report_check_service.check_words(text, [line]) == []
    # the old line gave no reason, and the same sentence was refused
    old = Source("S158", "Peers without data, not in the table: GONE.NS", "This app")
    assert [problem.number for problem in report_check_service.check_words(text, [old])] == ["because"]
    # the next real report (the same day) said "was omitted because": the "because"
    # passed, and "omitted" was refused as a word no report had used. It is a plain
    # word for what the line says, and it is a known word now.
    text = "GONE.NS was omitted because it had no data [S158]."
    assert report_check_service.check_words(text, [line]) == []
    for word in ("omitted", "chose", "calculate"):
        assert word in report_check_service.KNOWN_WORDS


# 45. The two sides of a comparison. Found by trying the real source lines of Jamna Auto
#     (30 Dec 2026): a sentence that leaves an owner unsaid passed every check with the
#     two numbers of the Comparison line the wrong way round.
def swapped_sides(text: str) -> list[str]:
    return [problem.number for problem in report_check_service.check_sides(text, owner_sources())]


def test_the_two_numbers_of_a_comparison_line_are_read():
    sources = owner_sources()
    assert report_check_service.comparison_sides(sources[3]) == (Decimal("19.76"), Decimal("24.70"))
    assert report_check_service.comparison_sides(sources[4]) == (Decimal("19.76"), Decimal("21.58"))
    # a line about one item, an Order line and a Change line hold no such pair
    assert report_check_service.comparison_sides(sources[1]) is None
    assert report_check_service.comparison_sides(sources[5]) is None
    # a note may say "is above" between two numbers; it is not a Comparison line
    note = Source("S70", "Note: debt of 149.74 crore in the file is above the market data figure of 11.91 crore", "This app")
    assert report_check_service.comparison_sides(note) is None
    text = "The note gives 11.91 crore [S70] for market data and 149.74 crore [S70] for the file."
    assert report_check_service.check_sides(text, owner_sources() + [note]) == []


def test_a_name_with_a_number_does_not_move_the_sides():
    line = Source(
        "S9", "Comparison: P/E of 3M India Limited, 19.76, is above that of 63 Moons Limited, 14.05",
        "This app", "pe", "63 Moons Limited",
    )
    assert report_check_service.comparison_sides(line) == (Decimal("19.76"), Decimal("14.05"))


def test_swapped_numbers_behind_a_lead_in_are_refused():
    # "peer median" stands in front of 24.70 and nothing in front of 19.76, so the owner
    # check finds nothing; the sentence still gives the company the number of the median
    text = "Compared with the peer median, P/E of 24.70 [S30] was below [S150] 19.76 [S7]."
    assert report_check_service.check_owners(text, owner_sources()) == []
    assert swapped_sides(text) == ["24.70"]
    problem = report_check_service.check_sides(text, owner_sources())[0]
    assert problem.paragraph == 0
    assert problem.reason == report_check_service.SIDES_SWAPPED
    assert "write the number of the company first" in problem.reason


def test_swapped_numbers_behind_one_owner_are_refused():
    text = "P/E was below [S150] the peer median, at 24.70 [S150] versus 19.76 [S150]."
    assert swapped_sides(text) == ["24.70"]
    text = "P/E was below [S151] Fiem Industries Limited, at 21.58 [S30] versus 19.76 [S7]."
    assert swapped_sides(text) == ["21.58"]


def test_the_numbers_in_the_order_of_the_line_pass():
    assert swapped_sides("Compared with the peer median, P/E of 19.76 [S7] was below [S150] 24.70 [S150].") == []
    assert swapped_sides("P/E was below [S150] the peer median, at 19.76 [S7] versus 24.70 [S150].") == []
    assert swapped_sides("P/E of 19.76 [S7] was below [S150] the peer median of 24.70 [S150].") == []


def test_the_other_number_first_passes_when_every_owner_is_said():
    # both owners stand in front of their numbers: the owner check has judged them
    text = "The peer median P/E was 24.70 [S150], and the company's P/E of 19.76 [S7] was below it [S150]."
    assert swapped_sides(text) == []
    assert report_check_service.check_owners(text, owner_sources()) == []
    # one owner unsaid is enough for the order to count
    text = "The peer median P/E was 24.70 [S150], and P/E of 19.76 [S7] was below it [S150]."
    assert swapped_sides(text) == ["24.70"]
    text = "A P/E of 24.70 [S150] stood against the company's P/E of 19.76 [S7], which was below [S150]."
    assert swapped_sides(text) == ["24.70"]


def test_one_number_of_the_line_alone_is_not_judged():
    assert swapped_sides("The peer median P/E was 24.70 [S150].") == []
    assert swapped_sides("P/E was 19.76 [S150], below the peer median [S150].") == []
    # a sentence that cites no Comparison line is not judged at all
    assert swapped_sides("P/E of 21.58 [S30] and P/E of 19.76 [S7] are in the table.") == []
    # a tag that no source has
    assert swapped_sides("P/E of 24.70 [S999] was below 19.76 [S998].") == []


def test_the_numbers_of_another_sentence_are_not_mixed_in():
    # 24.70 stands in the first sentence, the Comparison line is cited in the second
    text = "The table shows 24.70 [S150]. P/E of 19.76 [S7] was below the peer median [S150]."
    assert swapped_sides(text) == []
    # and a swapped pair in the second paragraph is reported with its paragraph
    text = "The peers are in the table [S1].\nCompared with the peer median, P/E of 24.70 [S150] was below 19.76 [S150]."
    problems = report_check_service.check_sides(text, owner_sources())
    assert [(problem.paragraph, problem.number) for problem in problems] == [(1, "24.70")]


def test_a_number_given_twice_is_refused_only_when_every_mention_is_swapped():
    # 24.70 is said again behind 19.76: the sentence does give the numbers in the order of the line
    text = "Against 24.70 [S150], P/E of 19.76 [S7] was below [S150] the peer median of 24.70 [S150]."
    assert swapped_sides(text) == []
    # the number of the company twice, both behind the other one
    text = "Against 24.70 [S150], P/E of 19.76 [S7] was below it [S150], at 19.76 [S7]."
    assert swapped_sides(text) == ["24.70"]


def test_the_number_of_the_company_in_front_and_behind_passes():
    text = "P/E of 19.76 [S7] was below [S150] the peer median of 24.70 [S150], against its own 19.76 [S7]."
    assert swapped_sides(text) == []


def test_a_swapped_pair_is_reported_once():
    text = "Compared with the peer median, P/E of 24.70 [S150] was below [S150] 19.76 [S150]."
    assert swapped_sides(text) == ["24.70"]


def test_two_lines_in_one_sentence_are_judged_one_by_one():
    # the median pair is in order, the pair of the peer is swapped
    text = (
        "P/E of 19.76 [S7] was below [S150] the peer median of 24.70 [S150], "
        "and against Fiem Industries Limited the numbers were 21.58 [S30] and 19.76 [S7], below [S151]."
    )
    assert swapped_sides(text) == []  # 19.76 stands in front of 21.58 too: its first mention counts
    text = (
        "Against Fiem Industries Limited the numbers were 21.58 [S30] and 19.76 [S7], below [S151], "
        "and the peer median was 24.70 [S150]."
    )
    assert swapped_sides(text) == ["21.58"]


def test_equal_numbers_have_no_order():
    line = Source(
        "S152", "Comparison: P/E of Jamna Auto Industries Limited, 19.76, is equal to the peer median of 19.76",
        "This app", "pe", "median",
    )
    sources = owner_sources() + [line]
    text = "Compared with the peer median, P/E of 19.76 [S152] was equal to 19.76 [S152]."
    assert report_check_service.check_sides(text, sources) == []


def test_a_year_is_not_taken_for_a_number_of_the_line():
    company = owner_sources()[0]
    line = Source(
        "S20", "Comparison: Revenue of Jamna Auto Industries Limited, 2,026.00 crore, is above the peer median of 1,500.00 crore",
        "This app", "revenue", "median",
    )
    # the year 2026 in front must not count as a mention of 2,026.00
    text = "In FY2026, compared with the peer median, revenue of 1,500.00 crore [S20] was above [S20] 2,026.00 crore [S20]."
    found = report_check_service.check_sides(text, [company, line])
    assert [problem.number for problem in found] == ["1,500.00"]


def test_the_name_check_runs_the_check_of_the_sides_too():
    text = "Compared with the peer median, P/E of 24.70 [S150] was below [S150] 19.76 [S150]."
    reasons = [problem.reason for problem in report_check_service.check_names(text, owner_sources())]
    assert report_check_service.SIDES_SWAPPED in reasons


def test_the_check_of_the_sides_works_without_the_company_line():
    # the left number of a Comparison line is the company's by the way the line is built
    sources = owner_sources()[1:]
    text = "Compared with the peer median, P/E of 24.70 [S150] was below [S150] 19.76 [S150]."
    assert [problem.number for problem in report_check_service.check_sides(text, sources)] == ["24.70"]


# 46. A comma behind a year. "2025," was read as a number with its comma and so was not
#     seen as a year: the year check refused a right sentence and missed half of a wrong
#     one (found 30 Dec 2026 while testing the check of the sides).
def comma_year_sources():
    return [
        Source(
            "S67",
            "Change: Revenue rose from 2,270.14 crore in FY2025 (year ended 2025-03-31) "
            "to 2,611.59 crore in FY2026 (year ended 2026-03-31)",
            "This app", "revenue",
        ),
        Source("S8", "Revenue, FY2026 (year ended 2026-03-31): 2,611.59 crore", "Yahoo", "revenue"),
    ]


def years_refused_with_a_comma(text: str) -> list[str]:
    return [problem.number for problem in report_check_service.check_years(text, comma_year_sources())]


def test_a_right_sentence_with_a_comma_behind_the_year_passes():
    assert years_refused_with_a_comma("Revenue was 2,270.14 crore in FY2025, and 2,611.59 crore in FY2026 [S67].") == []
    assert years_refused_with_a_comma("In FY2026, revenue was 2,611.59 crore [S8].") == []


def test_swapped_years_with_a_comma_behind_the_year_are_refused():
    text = "Revenue was 2,611.59 crore in FY2025, and 2,270.14 crore in FY2026 [S67]."
    assert years_refused_with_a_comma(text) == ["2,611.59", "2,270.14"]


def test_a_wrong_year_in_front_with_a_comma_is_refused():
    text = "In FY2025, revenue was 2,611.59 crore [S8]."
    assert years_refused_with_a_comma(text) == ["2,611.59"]
    # the number check shows the year without the comma
    found = report_check_service.check_text(text, comma_year_sources())
    assert [problem.number for problem in found] == ["2025"]
