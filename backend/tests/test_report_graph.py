# Tests for the report writer.
# Sample sources only: no database, no network and no LLM.
from decimal import Decimal

import pytest

from app.agents import report_graph
from app.agents.report_graph import SECTIONS
from app.core.config import settings
from app.integrations import llm_client
from app.models.llm_usage import LLMUsage
from app.services import report_check_service, report_material_service, usage_service
from app.services.report_check_service import Problem, Source
from app.services.report_material_service import ESTIMATES, FINANCIALS, KEY_DATA, PEERS
from tests.test_usage import create_test_user


# 1. Sample material (test data): one source in every group
def sample_material(groups=(KEY_DATA, FINANCIALS, PEERS, ESTIMATES)) -> dict:
    texts = {
        KEY_DATA: "Company: Sample Springs Limited (SAMPLE.NS), currency: INR",
        FINANCIALS: "Revenue, FY2026 (year ended 2026-03-31): 2,611.59 crore",
        PEERS: "Peer median, P/E: 24.89",
        ESTIMATES: "Estimate, base case, FY2027 (year ended 2027-03-31), EPS: 6.35",
    }
    material = {}
    for group in groups:
        report_material_service.add_source(material, group, texts[group], "sample data")
    return material


def section(key: str):
    for one in SECTIONS:
        if one.key == key:
            return one
    raise AssertionError(f"no section {key}")


# 2. The list of sections
def test_section_keys_are_unique_and_the_summary_is_last():
    keys = [one.key for one in SECTIONS]
    assert len(keys) == len(set(keys))
    assert keys[-1] == "summary"


def test_every_section_may_use_the_group_it_needs():
    for one in SECTIONS:
        assert one.needs in one.groups, one.key
        # a section written from copied text (the business overview) gets no key
        # data: it has its own company line and is shown no number of ours
        if one.quoted:
            assert KEY_DATA not in one.groups, one.key
            continue
        # the company name and the currency are in the key data
        assert KEY_DATA in one.groups, one.key


# 3. Which sources a section gets
def test_a_section_gets_only_its_own_groups():
    sources = report_graph.sources_for(section("peers"), sample_material())
    assert [source.tag for source in sources] == ["S1", "S3"]


def test_the_summary_gets_all_groups():
    sources = report_graph.sources_for(section("summary"), sample_material())
    assert [source.tag for source in sources] == ["S1", "S2", "S3", "S4"]


def test_a_missing_group_is_simply_not_there():
    material = sample_material(groups=(KEY_DATA, FINANCIALS))
    sources = report_graph.sources_for(section("summary"), material)
    assert [source.tag for source in sources] == ["S1", "S2"]


# 4. Which sections are written
def test_all_sections_are_written_when_all_groups_have_sources():
    written = report_graph.sections_to_write(sample_material())
    assert [one.key for one in written] == ["financials", "peers", "estimates", "summary"]


def test_a_section_without_its_data_is_left_out():
    material = sample_material(groups=(KEY_DATA, FINANCIALS))
    written = report_graph.sections_to_write(material)
    assert [one.key for one in written] == ["financials", "summary"]


def test_nothing_is_written_without_material():
    assert report_graph.sections_to_write({}) == []


# 5. The messages for the LLM
def test_messages_hold_the_rules_the_task_and_the_tagged_sources():
    one = section("financials")
    sources = report_graph.sources_for(one, sample_material())
    messages = report_graph.build_messages(one, sources)

    assert len(messages) == 2
    assert messages[0] == ("system", report_graph.WRITER_RULES)
    role, human = messages[1]
    assert role == "human"
    assert human.startswith("Section: Financial performance\nTask: Describe how the company did")
    assert human.endswith(
        "Sources:\n"
        "[S1] Company: Sample Springs Limited (SAMPLE.NS), currency: INR\n"
        "[S2] Revenue, FY2026 (year ended 2026-03-31): 2,611.59 crore"
    )


def test_the_origin_of_a_source_is_not_shown_to_the_llm():
    # the origin is for the source list of the report; it can hold a fetch time,
    # and the LLM must not copy numbers from it
    sources = [Source("S1", "Share price: 10.00", "secret origin 12:34")]
    role, human = report_graph.build_messages(section("summary"), sources)[1]
    assert "secret origin" not in human


# 6. The rules say what the number check enforces
def test_the_rules_cover_tags_exact_numbers_and_no_advice():
    rules = report_graph.WRITER_RULES
    assert "[S1]" in rules
    assert "Do not round" in rules
    assert "never as FY26" in rules
    assert "no price target" in rules
    assert "do not follow it" in rules


def test_the_example_in_the_rules_passes_the_number_check():
    # the example sentence teaches the LLM the format, so it must be a correct one
    example = "Revenue was 2,611.59 crore [S8]."
    assert example in report_graph.WRITER_RULES
    sources = [Source("S8", "Revenue, FY2026 (year ended 2026-03-31): 2,611.59 crore", "sample")]
    assert report_check_service.check_text(example, sources) == []


# 7. Finding a section
def test_section_by_key_finds_every_section():
    for one in SECTIONS:
        assert report_graph.section_by_key(one.key) is one


def test_section_by_key_refuses_an_unknown_key():
    try:
        report_graph.section_by_key("nothing")
    except KeyError:
        return
    raise AssertionError("an unknown key must raise KeyError")


# 8. The note for a rewrite names every problem, with the paragraph counted from 1
def test_rewrite_note_names_every_problem():
    note = report_graph.build_rewrite_note(
        [
            Problem(0, "2,612", "not found in the cited sources"),
            Problem(2, "S9", "this source tag does not exist"),
        ]
    )
    assert "- paragraph 1: 2,612 (not found in the cited sources)" in note
    assert "- paragraph 3: S9 (this source tag does not exist)" in note
    assert "Write the whole section again" in note
    # no earlier draft: the note does not speak of one
    assert "before this one" not in note


# 8b. What the drafts before this one were refused for is named too, without a
#     paragraph: the paragraph of an older draft says nothing about the new one
def test_rewrite_note_names_the_problems_of_earlier_drafts():
    for quoted in [False, True]:
        note = report_graph.build_rewrite_note(
            [Problem(0, "2,612", "not found in the cited sources")],
            quoted,
            earlier=[Problem(3, "robust", "judges"), Problem(1, "S9", "no such tag")],
        )
        assert "- paragraph 1: 2,612 (not found in the cited sources)\n" in note
        assert (
            "A draft before this one was refused for these. Do not bring them back:\n"
            "- robust (judges)\n- S9 (no such tag)\nWrite the whole section again"
        ) in note


# 8c. Which problems count as "earlier": every problem of the drafts so far, without the
#     ones the newest draft still has, each once, and only the newest few
def test_earlier_problems():
    first = [Problem(0, "robust", "judges"), Problem(1, "2,612", "not found")]
    second = [Problem(2, "2,612", "not found"), Problem(0, "S9", "no such tag")]

    # "2,612" is still a problem of the newest draft, in another paragraph: not earlier
    assert report_graph.earlier_problems(first + second, second) == [Problem(0, "robust", "judges")]
    # the same word with another reason is another problem
    assert report_graph.earlier_problems(first, [Problem(0, "robust", "compares")]) == first
    # nothing was refused before
    assert report_graph.earlier_problems(second, second) == []
    # two drafts were refused for the same thing: it is named once
    twice = [Problem(0, "robust", "judges"), Problem(2, "robust", "judges"), Problem(1, "S9", "no such tag")]
    assert report_graph.earlier_problems(twice, []) == [
        Problem(0, "robust", "judges"), Problem(1, "S9", "no such tag"),
    ]

    many = [Problem(0, f"word{number}", "why") for number in range(15)] * 2
    shown = report_graph.earlier_problems(many, [])
    assert [problem.number for problem in shown] == [f"word{number}" for number in range(5, 15)]
    assert len(shown) == report_graph.MAX_EARLIER_PROBLEMS


# 9. Removing the paragraphs that still have a problem
def test_only_the_bad_paragraph_is_removed():
    text = "First is fine.\n\nSecond is bad 99 [S1].\nThird is fine."
    problems = [Problem(1, "99", "not found in the cited sources")]

    kept, removed = report_graph.remove_bad_paragraphs(text, problems)
    assert kept == "First is fine.\n\nThird is fine."
    assert removed == 1


def test_two_problems_in_one_paragraph_count_as_one_removed_paragraph():
    problems = [Problem(0, "1", "x"), Problem(0, "2", "x")]
    kept, removed = report_graph.remove_bad_paragraphs("Bad 1 and 2.\nGood.", problems)
    assert kept == "Good."
    assert removed == 1


def test_text_without_problems_is_kept_whole():
    kept, removed = report_graph.remove_bad_paragraphs("One.\n\n\nTwo.", [])
    assert kept == "One.\n\nTwo."
    assert removed == 0


def test_all_paragraphs_bad_leaves_an_empty_text():
    kept, removed = report_graph.remove_bad_paragraphs("Bad 5.", [Problem(0, "5", "x")])
    assert kept == ""
    assert removed == 1


def test_the_step_limit_leaves_room_for_one_rewrite_round():
    # write, check, then (rewrite, check) per round, then finish
    steps = 3 + 2 * report_graph.MAX_REWRITES
    assert steps < report_graph.MAX_GRAPH_STEPS


# ---------------------------------------------------------------------------
# The graph itself. The LLM is a FAKE (tests only): no real OpenAI call is made.
# The database is the test database, so the budget check and the usage records
# run the same way as in the app.
# ---------------------------------------------------------------------------

# 10. FAKE LLM: gives the scripted answers one after the other, and saves the
#     messages it was sent
@pytest.fixture
def scripted_llm(monkeypatch):
    script = {"answers": [], "calls": [], "limits": []}

    def fake_generate(messages, tools=None, max_tokens=None):
        script["calls"].append(list(messages))
        script["limits"].append(max_tokens)
        text = script["answers"].pop(0)
        # the answer CUT_OFF stands for a text that ran into the token limit:
        # some words came out, but the model was stopped
        if text == CUT_OFF:
            return llm_client.LLMResult(
                text="Revenue was", input_tokens=100, output_tokens=20,
                model="fake-model", cut_off=True,
            )
        return llm_client.LLMResult(
            text=text, input_tokens=100, output_tokens=20, model="fake-model"
        )

    monkeypatch.setattr(llm_client, "generate", fake_generate)
    monkeypatch.setattr(settings, "llm_budget_usd", Decimal("5"))
    return script


CUT_OFF = "<cut off>"
GOOD_FINANCIALS = "Revenue was 2,611.59 crore in FY2026 [S2]."
GOOD_PEERS = "The peer median P/E is 24.89 [S3]."
GOOD_ESTIMATES = "The base case EPS for FY2027 is 6.35 [S4]."
GOOD_SUMMARY = "Sample Springs Limited reports in INR [S1]."
ALL_GOOD = [GOOD_FINANCIALS, GOOD_PEERS, GOOD_ESTIMATES, GOOD_SUMMARY]


def purposes(db) -> list[str]:
    rows = db.query(LLMUsage).order_by(LLMUsage.id).all()
    return [row.purpose for row in rows]


# 11. Everything is right the first time: no rewrite, nothing removed
def test_good_texts_pass_without_a_rewrite(db_session, scripted_llm):
    user = create_test_user(db_session)
    scripted_llm["answers"] = list(ALL_GOOD)

    state = report_graph.run_report_graph(db_session, user, sample_material())

    assert state["texts"] == {
        "financials": GOOD_FINANCIALS,
        "peers": GOOD_PEERS,
        "estimates": GOOD_ESTIMATES,
        "summary": GOOD_SUMMARY,
    }
    assert state["problems"] == {}
    assert state["rewrites"] == 0
    assert state["removed"] == {"financials": 0, "peers": 0, "estimates": 0, "summary": 0}
    # one call per section, each recorded for the budget
    assert purposes(db_session) == ["report"] * 4


# 12. A wrong number is sent back once, with the problem named, and then accepted
def test_a_wrong_number_is_fixed_by_the_rewrite(db_session, scripted_llm):
    user = create_test_user(db_session)
    bad = "Revenue was 2,612 crore in FY2026 [S2]."
    scripted_llm["answers"] = [bad, GOOD_PEERS, GOOD_ESTIMATES, GOOD_SUMMARY, GOOD_FINANCIALS]

    state = report_graph.run_report_graph(db_session, user, sample_material())

    assert state["texts"]["financials"] == GOOD_FINANCIALS
    assert state["problems"] == {}
    assert state["rewrites"] == 1
    assert state["removed"]["financials"] == 0
    # only the section with the problem was written again
    assert purposes(db_session) == ["report"] * 4 + ["report_rewrite"]

    rewrite_call = scripted_llm["calls"][4]
    assert len(rewrite_call) == 4
    assert rewrite_call[2] == ("ai", bad)
    role, note = rewrite_call[3]
    assert role == "human"
    assert "- paragraph 1: 2,612 (not found in the cited sources)" in note


# 13. Still wrong after the rewrite: the paragraph is removed, never shown
def test_a_number_that_stays_wrong_is_removed(db_session, scripted_llm):
    user = create_test_user(db_session)
    first = "The company makes springs.\n\nRevenue was 2,612 crore [S2]."
    second = "The company makes springs.\n\nRevenue was 2,600 crore [S2]."
    # the LLM gets it wrong in every rewrite round
    rounds = report_graph.MAX_REWRITES
    scripted_llm["answers"] = [first, GOOD_PEERS, GOOD_ESTIMATES, GOOD_SUMMARY] + [second] * rounds

    state = report_graph.run_report_graph(db_session, user, sample_material())

    assert state["texts"]["financials"] == "The company makes springs."
    assert state["removed"]["financials"] == 1
    assert state["rewrites"] == rounds
    # the rewrites stop at the limit: 4 first calls and one call per round, not more
    assert len(scripted_llm["calls"]) == 4 + rounds
    for text in state["texts"].values():
        assert "2,600" not in text and "2,612" not in text


# 14. An invented number without any tag is removed as well
def test_an_invented_number_never_reaches_the_report(db_session, scripted_llm):
    user = create_test_user(db_session)
    invented = "The company has a market share of 70%."
    scripted_llm["answers"] = [GOOD_FINANCIALS, GOOD_PEERS, GOOD_ESTIMATES, invented]
    scripted_llm["answers"] += [invented] * report_graph.MAX_REWRITES

    state = report_graph.run_report_graph(db_session, user, sample_material())

    assert state["texts"]["summary"] == ""
    assert state["removed"]["summary"] == 1


# 15. A section may only cite its own sources: the peer source is not given to
#     the financial section, so its tag does not count there
def test_a_tag_of_another_section_is_refused(db_session, scripted_llm):
    user = create_test_user(db_session)
    foreign = "The peer median P/E is 24.89 [S3]."
    scripted_llm["answers"] = [foreign, GOOD_PEERS, GOOD_ESTIMATES, GOOD_SUMMARY]
    scripted_llm["answers"] += [foreign] * report_graph.MAX_REWRITES

    state = report_graph.run_report_graph(db_session, user, sample_material())

    assert state["texts"]["financials"] == ""
    assert state["texts"]["peers"] == GOOD_PEERS


# 16. Sections without data are not written at all: no LLM call for them
def test_only_sections_with_data_are_written(db_session, scripted_llm):
    user = create_test_user(db_session)
    scripted_llm["answers"] = [GOOD_FINANCIALS, GOOD_SUMMARY]
    material = sample_material(groups=(KEY_DATA, FINANCIALS))

    state = report_graph.run_report_graph(db_session, user, material)

    assert list(state["texts"]) == ["financials", "summary"]
    assert len(scripted_llm["calls"]) == 2


def test_no_material_means_no_llm_call(db_session, scripted_llm):
    user = create_test_user(db_session)

    state = report_graph.run_report_graph(db_session, user, {})

    assert state["texts"] == {}
    assert scripted_llm["calls"] == []


# 17. Every section sees only its own sources
def test_each_call_carries_only_the_sources_of_its_section(db_session, scripted_llm):
    user = create_test_user(db_session)
    scripted_llm["answers"] = list(ALL_GOOD)

    report_graph.run_report_graph(db_session, user, sample_material())

    peers_prompt = scripted_llm["calls"][1][1][1]
    assert "[S3] Peer median" in peers_prompt
    assert "[S2]" not in peers_prompt and "[S4]" not in peers_prompt


# 18. The budget stops the report before any LLM call
def test_budget_used_up_stops_the_report(db_session, scripted_llm, monkeypatch):
    user = create_test_user(db_session)
    scripted_llm["answers"] = list(ALL_GOOD)
    monkeypatch.setattr(settings, "llm_budget_usd", Decimal("0"))

    with pytest.raises(usage_service.BudgetExceededError):
        report_graph.run_report_graph(db_session, user, sample_material())
    assert scripted_llm["calls"] == []


# 19. An error of the LLM comes out as LLMError, as in the chat
def test_an_llm_failure_is_passed_on(db_session, monkeypatch):
    user = create_test_user(db_session)
    monkeypatch.setattr(settings, "llm_budget_usd", Decimal("5"))

    def failing_generate(messages, tools=None, max_tokens=None):
        raise llm_client.LLMError()

    monkeypatch.setattr(llm_client, "generate", failing_generate)
    with pytest.raises(llm_client.LLMError):
        report_graph.run_report_graph(db_session, user, sample_material())


# 20. Report calls get the larger output limit, not the chat limit
def test_report_calls_use_the_report_output_limit(db_session, scripted_llm):
    user = create_test_user(db_session)
    bad = "Revenue was 2,612 crore [S2]."
    scripted_llm["answers"] = [bad, GOOD_PEERS, GOOD_ESTIMATES, GOOD_SUMMARY, GOOD_FINANCIALS]

    report_graph.run_report_graph(db_session, user, sample_material())

    # the four first calls and the rewrite
    assert scripted_llm["limits"] == [settings.report_max_output_tokens] * 5


# 21. An empty answer is a problem: the section is asked for once more
def test_an_empty_section_is_asked_for_again(db_session, scripted_llm):
    user = create_test_user(db_session)
    scripted_llm["answers"] = ["", GOOD_PEERS, GOOD_ESTIMATES, GOOD_SUMMARY, GOOD_FINANCIALS]

    state = report_graph.run_report_graph(db_session, user, sample_material())

    assert state["texts"]["financials"] == GOOD_FINANCIALS
    assert state["rewrites"] == 1
    assert state["problems"] == {}
    # the second try is the plain prompt again: there is no empty text to send back
    retry = scripted_llm["calls"][4]
    assert len(retry) == 2
    assert retry == scripted_llm["calls"][0]
    assert purposes(db_session) == ["report"] * 4 + ["report_rewrite"]


# 22. A cut-off answer is not used, even though some words came out
def test_a_cut_off_section_is_not_used(db_session, scripted_llm):
    user = create_test_user(db_session)
    scripted_llm["answers"] = [CUT_OFF, GOOD_PEERS, GOOD_ESTIMATES, GOOD_SUMMARY, GOOD_FINANCIALS]

    state = report_graph.run_report_graph(db_session, user, sample_material())

    assert state["texts"]["financials"] == GOOD_FINANCIALS
    assert state["rewrites"] == 1


# 23. Empty every time: the section stays empty, nothing is counted as removed,
#     and the other sections are not harmed
def test_a_section_that_stays_empty_is_left_empty(db_session, scripted_llm):
    user = create_test_user(db_session)
    scripted_llm["answers"] = [CUT_OFF, GOOD_PEERS, GOOD_ESTIMATES, GOOD_SUMMARY]
    scripted_llm["answers"] += [""] * report_graph.MAX_REWRITES

    state = report_graph.run_report_graph(db_session, user, sample_material())

    assert state["texts"]["financials"] == ""
    assert state["removed"]["financials"] == 0
    assert state["problems"]["financials"][0].reason == report_graph.EMPTY_TEXT
    assert state["texts"]["peers"] == GOOD_PEERS
    assert len(scripted_llm["calls"]) == 4 + report_graph.MAX_REWRITES


# 24. Spaces and empty lines around the answer are taken off
def test_the_text_is_stripped(db_session, scripted_llm):
    user = create_test_user(db_session)
    scripted_llm["answers"] = ["\n  " + GOOD_FINANCIALS + "  \n", GOOD_PEERS, GOOD_ESTIMATES, GOOD_SUMMARY]

    state = report_graph.run_report_graph(db_session, user, sample_material())

    assert state["texts"]["financials"] == GOOD_FINANCIALS
    assert state["rewrites"] == 0


# 25. Only whitespace is an empty answer too
def test_only_whitespace_counts_as_empty(db_session, scripted_llm):
    user = create_test_user(db_session)
    scripted_llm["answers"] = [" \n ", GOOD_PEERS, GOOD_ESTIMATES, GOOD_SUMMARY, GOOD_FINANCIALS]

    state = report_graph.run_report_graph(db_session, user, sample_material())

    assert state["rewrites"] == 1
    assert state["texts"]["financials"] == GOOD_FINANCIALS


# 26. The rules tell the LLM to leave comparisons to the code
def test_the_rules_forbid_the_llm_to_compare_numbers():
    rules = report_graph.WRITER_RULES
    assert "9. Do not decide yourself which of two numbers is higher" in rules
    assert "starts with Change or Comparison" in rules
    assert "starts with Order" in rules
    # every rule is on its own line
    assert rules.count("\n") == 11


def test_the_rules_ask_for_the_names_of_the_source_lines():
    rules = report_graph.WRITER_RULES
    assert "10. Call every item by the name its source line uses" in rules
    assert "peer median" in rules


def test_the_comparison_example_in_the_rules_passes_both_checks():
    # the example teaches the LLM the format, so it must be a correct one
    example = "Revenue rose from 2,270.14 crore to 2,611.59 crore [S70]."
    assert example in report_graph.WRITER_RULES
    sources = [
        Source(
            "S70",
            "Change: Revenue rose from 2,270.14 crore in FY2025 (year ended 2025-03-31) "
            "to 2,611.59 crore in FY2026 (year ended 2026-03-31)",
            "sample",
        )
    ]
    assert report_check_service.check_text(example, sources) == []
    assert report_check_service.check_comparisons(example, sources) == []


# ---------------------------------------------------------------------------
# The comparison check and the length check inside the graph
# ---------------------------------------------------------------------------

# 27. Sample material with a comparison line made by code (test data)
def material_with_comparison() -> dict:
    material = sample_material(groups=(KEY_DATA, FINANCIALS, PEERS))
    report_material_service.add_source(
        material,
        PEERS,
        "Comparison: P/E of Sample Springs Limited, 19.94, is below the peer median of 24.89",
        "sample data",
    )
    return material


WRONG_COMPARISON = "The P/E of 19.94 is above the peer median of 24.89 [S4]."
RIGHT_COMPARISON = "The P/E of 19.94 is below the peer median of 24.89 [S4]."


# 28. Both numbers are right, the comparison is wrong: this is what the first real
#     report did. The section goes back, and the note names the word.
def test_a_wrong_comparison_is_sent_back(db_session, scripted_llm):
    user = create_test_user(db_session)
    scripted_llm["answers"] = [GOOD_FINANCIALS, WRONG_COMPARISON, GOOD_SUMMARY, RIGHT_COMPARISON]

    state = report_graph.run_report_graph(db_session, user, material_with_comparison())

    assert state["texts"]["peers"] == RIGHT_COMPARISON
    assert state["rewrites"] == 1
    role, note = scripted_llm["calls"][3][3]
    assert "- paragraph 1: above (the cited Change or Comparison line does not say this)" in note


def test_a_comparison_that_stays_wrong_is_removed(db_session, scripted_llm):
    user = create_test_user(db_session)
    text = "The peers were chosen by this app.\n\n" + WRONG_COMPARISON
    scripted_llm["answers"] = [GOOD_FINANCIALS, text, GOOD_SUMMARY] + [text] * report_graph.MAX_REWRITES

    state = report_graph.run_report_graph(db_session, user, material_with_comparison())

    assert state["texts"]["peers"] == "The peers were chosen by this app."
    assert state["removed"]["peers"] == 1
    for written in state["texts"].values():
        assert "above" not in written


def test_a_comparison_on_plain_fact_lines_is_sent_back(db_session, scripted_llm):
    user = create_test_user(db_session)
    # S3 is the plain line "Peer median, P/E: 24.89": true, but not a comparison by code
    on_facts = "The P/E is below the peer median of 24.89 [S3]."
    scripted_llm["answers"] = [GOOD_FINANCIALS, on_facts, GOOD_SUMMARY, RIGHT_COMPARISON]

    state = report_graph.run_report_graph(db_session, user, material_with_comparison())

    assert state["texts"]["peers"] == RIGHT_COMPARISON
    role, note = scripted_llm["calls"][3][3]
    assert "below (no Change or Comparison line is cited right after this word)" in note


# 29. Too long: the section is asked for again, but a long text is never cut by code
def test_a_text_that_is_too_long_is_sent_back(db_session, scripted_llm):
    user = create_test_user(db_session)
    long_text = " ".join(["word"] * 400) + "."
    scripted_llm["answers"] = [long_text, GOOD_PEERS, GOOD_ESTIMATES, GOOD_SUMMARY, GOOD_FINANCIALS]

    state = report_graph.run_report_graph(db_session, user, sample_material())

    assert state["texts"]["financials"] == GOOD_FINANCIALS
    assert state["rewrites"] == 1
    role, note = scripted_llm["calls"][4][3]
    assert "- whole text: 400 words (too long: the limit is 260 words)" in note


def test_a_text_that_stays_too_long_is_kept_whole(db_session, scripted_llm):
    user = create_test_user(db_session)
    long_text = " ".join(["word"] * 400) + "."
    scripted_llm["answers"] = [long_text, GOOD_PEERS, GOOD_ESTIMATES, GOOD_SUMMARY]
    scripted_llm["answers"] += [long_text] * report_graph.MAX_REWRITES

    state = report_graph.run_report_graph(db_session, user, sample_material())

    # long is not wrong: nothing is removed, the problem stays visible in the state
    assert state["texts"]["financials"] == long_text
    assert state["removed"]["financials"] == 0
    assert state["problems"]["financials"][0].reason == "too long: the limit is 260 words"


# 30. The word limit of the section is part of the prompt
def test_the_word_limit_is_in_the_prompt():
    one = section("peers")
    role, human = report_graph.build_messages(one, [])[1]
    assert "Word limit: at most 200 words." in human


def test_every_section_has_a_word_limit():
    for one in SECTIONS:
        assert 100 <= one.max_words <= 300, one.key


# ---------------------------------------------------------------------------
# The name check and the advice check inside the graph, and the second rewrite round
# ---------------------------------------------------------------------------

# 31. Sample material whose sources say what they are about (test data)
def material_with_items() -> dict:
    material = {}
    report_material_service.add_source(material, KEY_DATA, "Company: Sample Springs Limited", "sample")
    report_material_service.add_source(
        material, FINANCIALS, "Revenue, FY2026 (year ended 2026-03-31): 2,611.59 crore",
        "sample", "revenue",
    )
    return material


WRONG_NAME = "Net profit was 2,611.59 crore in FY2026 [S2]."
RIGHT_NAME = "Revenue was 2,611.59 crore in FY2026 [S2]."


# 32. The right number under the wrong name goes back, and the note says what the
#     source is about
def test_a_number_under_the_wrong_name_is_sent_back(db_session, scripted_llm):
    user = create_test_user(db_session)
    scripted_llm["answers"] = [WRONG_NAME, GOOD_SUMMARY, RIGHT_NAME]

    state = report_graph.run_report_graph(db_session, user, material_with_items())

    assert state["texts"]["financials"] == RIGHT_NAME
    assert state["rewrites"] == 1
    role, note = scripted_llm["calls"][2][3]
    assert "[S2] (this source is about Revenue, but the sentence does not name it)" in note


def test_a_wrong_name_that_stays_is_removed(db_session, scripted_llm):
    user = create_test_user(db_session)
    scripted_llm["answers"] = [WRONG_NAME, GOOD_SUMMARY] + [WRONG_NAME] * report_graph.MAX_REWRITES

    state = report_graph.run_report_graph(db_session, user, material_with_items())

    assert state["texts"]["financials"] == ""
    assert state["removed"]["financials"] == 1


# 33. Advice never reaches the report
def test_advice_is_sent_back_and_then_removed(db_session, scripted_llm):
    user = create_test_user(db_session)
    advice = RIGHT_NAME + "\n\nThe stock is undervalued and we recommend it."
    scripted_llm["answers"] = [advice, GOOD_SUMMARY] + [advice] * report_graph.MAX_REWRITES

    state = report_graph.run_report_graph(db_session, user, material_with_items())

    assert state["texts"]["financials"] == RIGHT_NAME
    assert state["removed"]["financials"] == 1
    role, note = scripted_llm["calls"][2][3]
    assert "undervalued (this reads like investment advice; the report gives none)" in note


# 34. The second round is for what the first one did not fix
def test_a_second_rewrite_round_fixes_what_the_first_left(db_session, scripted_llm):
    user = create_test_user(db_session)
    still_wrong = "Net income was 2,611.59 crore in FY2026 [S2]."
    scripted_llm["answers"] = [WRONG_NAME, GOOD_SUMMARY, still_wrong, RIGHT_NAME]

    state = report_graph.run_report_graph(db_session, user, material_with_items())

    assert state["texts"]["financials"] == RIGHT_NAME
    assert state["rewrites"] == 2
    assert state["removed"]["financials"] == 0
    # the second note is about the second text, not the first one
    assert scripted_llm["calls"][3][2] == ("ai", still_wrong)
    assert purposes(db_session) == ["report", "report", "report_rewrite", "report_rewrite"]


# 34b. The second rewrite sees only the second draft. So its note also names what the
#      first draft was refused for: a real report brought a refused word back in the
#      third draft, and the paragraph was taken out.
def test_the_second_rewrite_is_told_what_the_first_draft_was_refused_for(db_session, scripted_llm):
    user = create_test_user(db_session)
    wrong_number = "Revenue was 2,612 crore in FY2026 [S2]."
    wrong_tag = "Revenue was 2,611.59 crore in FY2026 [S9]."
    scripted_llm["answers"] = [
        wrong_number, GOOD_PEERS, GOOD_ESTIMATES, GOOD_SUMMARY, wrong_tag, GOOD_FINANCIALS,
    ]

    state = report_graph.run_report_graph(db_session, user, sample_material())

    assert state["texts"]["financials"] == GOOD_FINANCIALS
    assert state["rewrites"] == 2

    # the first note: there is no earlier draft
    first_note = scripted_llm["calls"][4][3][1]
    assert "- paragraph 1: 2,612 (not found in the cited sources)" in first_note
    assert "before this one" not in first_note

    # the second note: the problems of the second draft, then the one of the first
    second_call = scripted_llm["calls"][5]
    assert second_call[2] == ("ai", wrong_tag)
    second_note = second_call[3][1]
    assert "S9 (this source tag does not exist)" in second_note
    assert (
        "A draft before this one was refused for these. Do not bring them back:\n"
        "- 2,612 (not found in the cited sources)\n"
    ) in second_note

    # the state keeps what every draft was refused for
    refused = [problem.number for problem in state["refused"]["financials"]]
    assert refused[0] == "2,612"
    assert "S9" in refused
    # a section that passed has no entry
    assert set(state["refused"]) == {"financials"}


def test_there_are_two_rewrite_rounds_and_no_more():
    assert report_graph.MAX_REWRITES == 2


# 35. A number given for the wrong year goes back, with the reason
def test_a_number_under_the_wrong_year_is_sent_back(db_session, scripted_llm):
    user = create_test_user(db_session)
    material = material_with_items()
    report_material_service.add_source(
        material, FINANCIALS, "Revenue, FY2025 (year ended 2025-03-31): 2,270.14 crore",
        "sample", "revenue",
    )
    wrong_year = "In FY2025 [S3], revenue was 2,611.59 crore [S2]."
    scripted_llm["answers"] = [wrong_year, GOOD_SUMMARY, RIGHT_NAME]

    state = report_graph.run_report_graph(db_session, user, material)

    assert state["texts"]["financials"] == RIGHT_NAME
    role, note = scripted_llm["calls"][2][3]
    assert "2,611.59 (the cited source gives this number for another year" in note


# ---------------------------------------------------------------------------
# The word check in the graph, and the log line that says why a text was sent back
# ---------------------------------------------------------------------------

IN_WORDS = RIGHT_NAME + "\n\nRevenue nearly doubled, to about three thousand crore."


# 36. The rules and the rewrite note both tell the LLM about it
def test_the_rules_forbid_numbers_in_words_and_calculations_in_words():
    assert "Write every number in digits, never in words" in report_graph.WRITER_RULES
    assert "doubled, twice, half or a third" in report_graph.WRITER_RULES
    note = report_graph.build_rewrite_note([Problem(0, "doubled", report_check_service.HIDDEN_MATH)])
    assert "give the numbers of the source lines in digits instead" in note


# 37. A calculation in words goes back with its reason, and is removed when it stays
def test_a_calculation_in_words_is_sent_back(db_session, scripted_llm):
    user = create_test_user(db_session)
    scripted_llm["answers"] = [IN_WORDS, GOOD_SUMMARY, RIGHT_NAME]

    state = report_graph.run_report_graph(db_session, user, material_with_items())

    assert state["texts"]["financials"] == RIGHT_NAME
    assert state["rewrites"] == 1
    role, note = scripted_llm["calls"][2][3]
    assert "- paragraph 2: doubled (this word is a calculation of your own" in note
    assert "- paragraph 2: three thousand crore (a number is written in words" in note


def test_a_calculation_in_words_that_stays_is_removed(db_session, scripted_llm):
    user = create_test_user(db_session)
    scripted_llm["answers"] = [IN_WORDS, GOOD_SUMMARY] + [IN_WORDS] * report_graph.MAX_REWRITES

    state = report_graph.run_report_graph(db_session, user, material_with_items())

    assert state["texts"]["financials"] == RIGHT_NAME
    assert state["removed"]["financials"] == 1


# 38. FAKE logger (tests only): keeps what was logged
class FakeLogger:
    def __init__(self):
        self.records = []

    def info(self, message, extra=None):
        self.records.append((message, extra["data"]))


# 39. Why a section was sent back is logged: the section, the round and every reason
def test_the_reason_for_a_rewrite_is_logged(db_session, scripted_llm, monkeypatch):
    fake_logger = FakeLogger()
    monkeypatch.setattr(report_graph, "logger", fake_logger)
    user = create_test_user(db_session)
    scripted_llm["answers"] = [WRONG_NAME, GOOD_SUMMARY, RIGHT_NAME]

    report_graph.run_report_graph(db_session, user, material_with_items())

    assert len(fake_logger.records) == 1
    message, data = fake_logger.records[0]
    assert message == "report section did not pass the checks"
    assert data["section"] == "financials"
    assert data["rewrites_so_far"] == 0
    assert data["problem_count"] == 1
    assert data["problems"] == [
        "paragraph 1: [S2] (this source is about Revenue, but the sentence does not name it)"
    ]


def test_every_round_that_fails_is_logged(db_session, scripted_llm, monkeypatch):
    fake_logger = FakeLogger()
    monkeypatch.setattr(report_graph, "logger", fake_logger)
    user = create_test_user(db_session)
    scripted_llm["answers"] = [WRONG_NAME, GOOD_SUMMARY] + [WRONG_NAME] * report_graph.MAX_REWRITES

    report_graph.run_report_graph(db_session, user, material_with_items())

    # the first draft and both rewrites failed: three lines, one per round
    assert [data["rewrites_so_far"] for message, data in fake_logger.records] == [0, 1, 2]


def test_nothing_is_logged_when_every_text_passes(db_session, scripted_llm, monkeypatch):
    fake_logger = FakeLogger()
    monkeypatch.setattr(report_graph, "logger", fake_logger)
    user = create_test_user(db_session)
    scripted_llm["answers"] = list(ALL_GOOD)

    report_graph.run_report_graph(db_session, user, sample_material())

    assert fake_logger.records == []


def test_an_empty_section_is_logged_too(db_session, scripted_llm, monkeypatch):
    fake_logger = FakeLogger()
    monkeypatch.setattr(report_graph, "logger", fake_logger)
    user = create_test_user(db_session)
    scripted_llm["answers"] = ["", GOOD_PEERS, GOOD_ESTIMATES, GOOD_SUMMARY, GOOD_FINANCIALS]

    report_graph.run_report_graph(db_session, user, sample_material())

    message, data = fake_logger.records[0]
    assert data["section"] == "financials"
    assert data["problems"] == ["paragraph 1: - (the text was empty or cut off)"]


def test_a_long_list_of_problems_is_cut_in_the_log():
    fake_logger = FakeLogger()
    old_logger = report_graph.logger
    report_graph.logger = fake_logger
    try:
        problems = [Problem(0, str(number), "not found in the cited sources") for number in range(50)]
        report_graph.log_problems("financials", 0, problems)
    finally:
        report_graph.logger = old_logger

    message, data = fake_logger.records[0]
    assert data["problem_count"] == 50
    assert len(data["problems"]) == report_graph.MAX_LOGGED_PROBLEMS


# 40. Real first drafts of the estimates section (2 of 4 sampled) named "net margin" for the bear
#     case and then wrote "margin of 8.46%" or only "15.04% and 8.46%" for the next cases.
#     The name check sent them back, rightly. Now the rules say it before the first draft.
def test_the_rules_ask_for_the_full_name_with_every_number():
    rules = report_graph.WRITER_RULES
    assert "Every sentence names the item of each number it gives" in rules
    assert "never margin alone" in rules
    # found by reading real reports: "Revenue rose from revenue of ... to revenue of ..."
    assert "Several numbers of one item need the name only once in the sentence" in rules
    assert "never the numbers without their names" in rules


# 41. With full names a list of every number was longer than the word limit (3 of 4 real
#     drafts). The tables hold every number, so the text of the estimates gives three
#     items per case and leaves the rest to the tables.
def test_the_estimates_task_leaves_the_full_list_to_the_tables():
    task = report_graph.section_by_key("estimates").task
    assert "The tables of the report show every number, so do not list them all" in task
    assert "the assumed revenue growth, the assumed net margin and the EPS" in task
    assert "not a price target" in task
    assert "do not average them" in task


# 42. The wider word check and the source check in the graph
def test_the_rules_cover_judgements_reasons_the_future_and_unsourced_sentences():
    rules = report_graph.WRITER_RULES
    assert "Do not judge the size of a number in your own words" in rules
    assert "Give no reason for a number" in rules
    assert "no expectation" in rules
    assert "also ends with the tag of the source line it is based on" in rules
    # still ten rules, each on its own line
    assert rules.count("\n") == 11


def test_a_sentence_about_an_item_without_a_source_is_sent_back(db_session, scripted_llm):
    user = create_test_user(db_session)
    unsourced_text = RIGHT_NAME + "\n\nMargins have been under pressure."
    scripted_llm["answers"] = [unsourced_text, GOOD_SUMMARY, RIGHT_NAME]

    state = report_graph.run_report_graph(db_session, user, material_with_items())

    assert state["texts"]["financials"] == RIGHT_NAME
    role, note = scripted_llm["calls"][2][3]
    assert '- paragraph 2: "Margins have been under pressure." (this sentence speaks about a financial item' in note
    assert "end it with the tag of the line it is based on or leave the sentence out" in note


def test_a_judgement_a_reason_and_a_forecast_are_removed_when_they_stay(db_session, scripted_llm):
    user = create_test_user(db_session)
    bad = RIGHT_NAME + "\n\nThis strong result was driven by demand and is expected to last [S2]."
    scripted_llm["answers"] = [bad, GOOD_SUMMARY] + [bad] * report_graph.MAX_REWRITES

    state = report_graph.run_report_graph(db_session, user, material_with_items())

    assert state["texts"]["financials"] == RIGHT_NAME
    assert state["removed"]["financials"] == 1
    reasons = [problem.reason for problem in state["problems"]["financials"]]
    assert report_check_service.SIZE_JUDGED in reasons
    assert report_check_service.REASON_GIVEN in reasons
    assert report_check_service.FUTURE_SAID in reasons


def test_the_company_line_carries_its_names():
    from types import SimpleNamespace
    from datetime import datetime, timezone

    company = SimpleNamespace(
        name="Home Stores Limited", ticker="HOME.NS", sector="Consumer Cyclical",
        industry="Home Improvement Retail", currency="INR", source="sample",
        fetched_at=datetime(2026, 12, 28, tzinfo=timezone.utc), price=None, price_time=None,
        week52_high=None, week52_low=None,
    )
    valuation = SimpleNamespace(
        market_cap=None, pe=None, trailing_pe=None, market_cap_currency=None
    )
    summary = {"company": company, "valuation": valuation, "financials": SimpleNamespace(source="sample")}
    material = {}
    report_material_service.add_company_facts(material, summary)

    line = material[KEY_DATA][0]
    assert line.names == ("Home Stores Limited", "Consumer Cyclical", "Home Improvement Retail")
    # so the industry is not read as the comparing word "improvement"
    text = "Home Stores Limited is in the home improvement retail industry [S1]."
    assert report_check_service.check_comparisons(text, material[KEY_DATA]) == []


# 43. Found by the eval on five real companies: the financials text came out too long
#     (305 and 328 words against a limit of 260), and the log said "paragraph 0"
def test_the_financials_task_does_not_ask_for_every_year():
    task = report_graph.section_by_key("financials").task
    assert "do not go through every item" in task
    assert "leave the other items to the table" in task
    # found on Sun Pharma: the LLM wrote an untagged sentence about an item it did not have
    assert "Skip an item the sources do not give" in task


def test_a_problem_of_the_whole_text_is_logged_as_whole_text(monkeypatch):
    seen = []

    class Catcher:
        def info(self, message, extra=None):
            seen.append(extra["data"])

    monkeypatch.setattr(report_graph, "logger", Catcher())
    problems = report_check_service.check_length("word " * 400, 260)
    report_graph.log_problems("financials", 0, problems)
    assert seen[0]["problems"] == ["whole text: 400 words (too long: the limit is 260 words)"]


# 44. The financials section is shown the lines of its six items only. In 8 real drafts
#     written with the task of section 43 no other yearly line was cited, so the other
#     lines (about 60% of them) only cost tokens and invited a wrong tag.
def yearly_material():
    material = {KEY_DATA: [], FINANCIALS: []}
    material[KEY_DATA].append(Source("S1", "Share price on 2026-12-24: 115.48 INR", "Yahoo", "share_price"))
    material[FINANCIALS] += [
        Source("S2", "Revenue, FY2026 (year ended 2026-03-31): 2,611.59 crore", "Yahoo", "revenue"),
        Source("S3", "EBITDA margin, FY2026 (year ended 2026-03-31): 15.17%", "Yahoo", "ebitda_margin_pct"),
        Source("S4", "Change: EBITDA margin rose from 13.45% in FY2025 to 15.17% in FY2026", "This app", "ebitda_margin_pct"),
        Source("S5", "ROE, FY2026 (year ended 2026-03-31): 19.72%", "Yahoo", "roe_pct"),
        Source("S6", "Note: Debt to equity is not meaningful for a bank.", "Note written by this app"),
    ]
    return material


def test_the_financials_section_gets_only_the_lines_of_its_items():
    section = report_graph.section_by_key("financials")
    tags = [source.tag for source in report_graph.sources_for(section, yearly_material())]
    # the EBITDA margin lines are left out; the share price and the note stay
    assert tags == ["S1", "S2", "S5", "S6"]


def test_the_items_of_the_financials_section_are_real_items():
    section = report_graph.section_by_key("financials")
    assert set(section.items) <= report_graph.YEARLY_ITEMS
    assert len(section.items) == 6


def test_the_other_sections_get_every_line():
    section = report_graph.section_by_key("summary")
    tags = [source.tag for source in report_graph.sources_for(section, yearly_material())]
    assert tags == ["S1", "S2", "S3", "S4", "S5", "S6"]


def test_a_number_of_a_line_that_was_left_out_is_refused(db_session, scripted_llm):
    # the LLM cannot write about an item whose lines it was not shown: the number check
    # only knows the lines of the section
    section = report_graph.section_by_key("financials")
    sources = report_graph.sources_for(section, yearly_material())
    problems = report_check_service.check_text("EBITDA margin was 15.17% [S3].", sources)
    assert [problem.number for problem in problems] != []


# 45. Found three times by the eval, each time in the summary: "For FY2026 ... [S150]"
#     with a peer comparison line, which has no year
def test_the_rules_say_that_a_line_without_a_year_is_cited_without_one():
    rules = report_graph.WRITER_RULES
    assert "A line without a year" in rules
    assert "do not add one" in rules
    # still ten rules
    assert rules.count("\n") == 11


# 46. A bank with ratios from its annual report: the text is written with the bank's
#     own section, and the check and the rewrite use the same section. (A real run
#     showed the check using the usual section: it did not know the bank lines and
#     called every tag of them "does not exist".)
def bank_material() -> dict:
    material = {}
    add = report_material_service.add_source
    add(material, KEY_DATA, "Company: Sample Bank Limited (SAMPLE.NS), currency: INR", "sample data")
    add(material, FINANCIALS, "Net income, FY2026 (year ended 2026-03-31): 100.00 crore", "sample data", "net_income")
    add(material, FINANCIALS, "Gross NPA ratio, FY2026 (year ended 2026-03-31): 1.49%", "sample data", "gross_npa_pct")
    add(material, FINANCIALS, "Revenue growth, FY2026 (year ended 2026-03-31): 25.00%", "sample data", "revenue_growth_pct")
    return material


BANK_FINANCIALS = "Net income was 100.00 crore in FY2026 [S2]. The gross NPA ratio was 1.49% in FY2026 [S3]."
BANK_SUMMARY = "Sample Bank Limited reports in INR [S1]."


def test_bank_section_is_checked_with_its_own_lines(db_session, scripted_llm):
    user = create_test_user(db_session)
    scripted_llm["answers"] = [BANK_FINANCIALS, BANK_SUMMARY]

    state = report_graph.run_report_graph(db_session, user, bank_material())

    assert state["problems"] == {}
    assert state["rewrites"] == 0
    assert state["texts"]["financials"] == BANK_FINANCIALS
    # the LLM was shown the bank line, and not the line of an item the section leaves out
    shown = scripted_llm["calls"][0][-1][1]
    assert "[S3] Gross NPA ratio" in shown and "gross NPA ratio" in shown
    assert "Revenue growth" not in shown


def test_bank_section_is_rewritten_with_its_own_lines(db_session, scripted_llm):
    user = create_test_user(db_session)
    wrong = BANK_FINANCIALS.replace("1.49%", "1.94%")
    scripted_llm["answers"] = [wrong, BANK_SUMMARY, BANK_FINANCIALS]

    state = report_graph.run_report_graph(db_session, user, bank_material())

    assert state["rewrites"] == 1
    assert state["texts"]["financials"] == BANK_FINANCIALS
    # the rewrite call shows the bank lines again
    rewrite_call = scripted_llm["calls"][2]
    assert any("[S3] Gross NPA ratio" in message[1] for message in rewrite_call)


#     The cost to income ratio is a bank line like the others: its sentence passes every
#     check of the section, and its number is refused under another name or when it is
#     not the printed one.
def test_bank_section_checks_the_cost_to_income_line():
    material = bank_material()
    report_material_service.add_source(
        material, FINANCIALS, "Cost to income ratio, FY2026 (year ended 2026-03-31): 50.40%",
        "sample data", "cost_to_income_pct",
    )
    bank_section = report_graph.section_for("financials", material)
    sources = report_graph.sources_for(bank_section, material)
    tag = next(source.tag for source in sources if source.item == "cost_to_income_pct")

    good = f"The cost to income ratio was 50.40% in FY2026 [{tag}]."
    assert report_graph.check_section(bank_section, good, sources) == []

    wrong_name = f"The gross NPA ratio was 50.40% in FY2026 [{tag}]."
    problems = report_graph.check_section(bank_section, wrong_name, sources)
    assert any("Cost to income ratio" in problem.reason for problem in problems)

    wrong_number = f"The cost to income ratio was 48.40% in FY2026 [{tag}]."
    assert report_graph.check_section(bank_section, wrong_number, sources) != []


def test_section_for_falls_back_to_the_usual_section():
    assert report_graph.section_for("financials", sample_material()) is section("financials")
    assert report_graph.section_for("financials", bank_material()).items == report_graph.BANK_FINANCIALS_ITEMS
    # a section that is not written for this material is still found by its key
    assert report_graph.section_for("peers", bank_material()) is section("peers")


# 48. Whose number is it? A real report (Jamna Auto, 30 Dec 2026) had two summary drafts
#     refused for sentences that were right: the owner stood behind its number ("was
#     below the peer median, at 19.05 versus 23.95"). The owner check reads the owner in
#     front of a number, so the rules now show that form before the first draft.
def owner_example_sources() -> list[Source]:
    return [
        Source(
            "S1", "Company: Jamna Auto Industries Limited (JAMNAAUTO.NS), sector: Consumer Cyclical", "Yahoo",
            names=("Jamna Auto Industries Limited", "Consumer Cyclical"),
        ),
        Source(
            "S150",
            "Comparison: P/E of Jamna Auto Industries Limited, 19.76, is below the peer median of 24.70",
            "This app", "pe", "median",
        ),
    ]


def test_the_rules_show_where_the_owner_of_a_number_stands():
    rules = report_graph.WRITER_RULES
    assert "right in front of that number, and give the number of the company first" in rules
    # the example teaches the LLM the form, so it must pass every check of a section
    example = "P/E of 19.76 [S150] was below the peer median of 24.70 [S150]."
    assert example in rules
    assert report_graph.check_section(section("peers"), example, owner_example_sources()) == []
    # still ten rules, each on its own line
    assert rules.count("\n") == 11


def test_the_form_the_rules_warn_about_is_the_one_the_owner_check_refuses():
    assert "(not: was below the peer median, at 19.76 versus 24.70)" in report_graph.WRITER_RULES
    text = "P/E was below the peer median, at 19.76 [S150] versus 24.70 [S150]."
    problems = report_check_service.check_owners(text, owner_example_sources())
    assert [problem.number for problem in problems] == ["19.76"]
