# Tests for the parts of the report eval that need no LLM (evals/run_report_eval.py).
# The eval itself calls the real LLM and is run by hand; here the report is a fake one.
import logging
from decimal import Decimal
from types import SimpleNamespace

from evals import run_report_eval
from tests.test_usage import create_test_user


# 1. The plain words of a text
def test_plain_words_leaves_out_names_and_numbers():
    text = "Revenue of Jamna Auto was 2,611.59 crore in FY2026 [S8], and the P/E was 19.72."
    assert run_report_eval.plain_words(text) == {"of", "was", "crore", "in", "and", "the"}


def test_the_known_words_file_holds_no_judging_word():
    from app.services import report_check_service

    known = report_check_service.KNOWN_WORDS
    assert "revenue" in known
    for word in sorted(known):
        assert report_check_service.check_words(f"It was {word} then.") == [], word


# 2. The handler keeps the lines of the report writer about refused drafts
def test_the_catcher_keeps_only_the_lines_about_problems():
    catcher = run_report_eval.ProblemCatcher()
    logger = logging.getLogger("tests.report_eval")
    logger.setLevel(logging.INFO)
    logger.addHandler(catcher)
    try:
        logger.info("something else")
        logger.info("not passed", extra={"data": {"section": "peers", "problems": ["x"]}})
    finally:
        logger.removeHandler(catcher)
    assert catcher.found == [{"section": "peers", "problems": ["x"]}]


# 3. One report: the counts and the printed lines
def fake_report():
    sections = [
        SimpleNamespace(
            key="summary", title="Summary", text="Revenue was 10 crore [1].", removed_paragraphs=0, note=""
        ),
        SimpleNamespace(
            key="peers", title="Peer comparison", text="Its debt looks zesty and peppy [2].", removed_paragraphs=1,
            note="",
        ),
        SimpleNamespace(key="estimates", title="Estimates", text="", removed_paragraphs=0, note=""),
    ]
    # the source lines of the footnotes: a word they say is not a new word
    footnotes = [
        SimpleNamespace(number=1, origin="Example data", lines=["Industry: Peppy Snacks", "Revenue, FY2026: 10 crore."])
    ]
    return SimpleNamespace(
        company_name="Example Limited", sections=sections, footnotes=footnotes, rewrites=1, missing=[]
    )


def test_one_report_is_counted_and_printed(db_session, monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(run_report_eval, "OUTPUT_FOLDER", tmp_path)
    user = create_test_user(db_session)
    catcher = run_report_eval.ProblemCatcher()

    def fake_build(db, user, ticker):
        # the report writer would log this line for the refused first draft
        catcher.found.append(
            {"section": "peers", "rewrites_so_far": 0, "problem_count": 1, "problems": ["paragraph 1: x (why)"]}
        )
        return fake_report()

    monkeypatch.setattr(run_report_eval.report_service, "build_report", fake_build)
    known = {"revenue", "was", "crore", "its", "debt", "looks", "and"}
    counts = run_report_eval.try_one(db_session, user, "EXAMPLE.NS", catcher, known)

    # the estimates section has no text and no refused draft: it was not written
    assert counts["sections"] == 2
    assert counts["clean"] == 1
    assert counts["rewrites"] == 1
    assert counts["removed"] == 1
    # "peppy" stands in a source line, so only "zesty" is new
    assert counts["new"] == {"zesty"}

    printed = capsys.readouterr().out
    assert "EXAMPLE.NS | Example Limited" in printed
    assert "first draft: 1 problems" in printed
    assert "draft 1: paragraph 1: x (why)" in printed
    assert "new words: ['zesty']" in printed

    # the finished text is saved, so that a person can read it
    saved = (tmp_path / "EXAMPLE.NS.txt").read_text(encoding="utf-8")
    assert "== Peer comparison ==\nIts debt looks zesty and peppy [2]." in saved
    assert "[1] Example data" in saved


def test_a_report_that_cannot_be_built_is_reported_not_raised(db_session, monkeypatch, capsys):
    user = create_test_user(db_session)

    def failing_build(db, user, ticker):
        raise ValueError("no data for this ticker")

    monkeypatch.setattr(run_report_eval.report_service, "build_report", failing_build)
    counts = run_report_eval.try_one(db_session, user, "NOPE", run_report_eval.ProblemCatcher(), set())
    assert counts["sections"] == 0
    assert "NO REPORT: ValueError: no data for this ticker" in capsys.readouterr().out


# 5. The business overview: its note and the piece it cites are saved with the text, so
#    a person can read every sentence against its piece. An overview of which no draft
#    passed is not in the report; its refused drafts are printed all the same.
def test_the_overview_is_saved_with_its_pieces(db_session, monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(run_report_eval, "OUTPUT_FOLDER", tmp_path)
    user = create_test_user(db_session)
    catcher = run_report_eval.ProblemCatcher()
    origin = 'Annual report uploaded by the organization ("sample.pdf", uploaded on 2026-12-20), PDF page 12'
    report = SimpleNamespace(
        company_name="Example Limited",
        sections=[
            SimpleNamespace(
                key="overview", title="Business overview", text="The company makes springs [1].",
                removed_paragraphs=0, note="This section repeats what the company says about itself.",
            ),
        ],
        footnotes=[
            SimpleNamespace(number=1, origin=origin, lines=["Annual report text: The Company makes springs."]),
            SimpleNamespace(number=2, origin="Example data", lines=["Revenue, FY2026: 10 crore."]),
        ],
        rewrites=0,
        missing=[],
    )
    monkeypatch.setattr(run_report_eval.report_service, "build_report", lambda db, user, ticker: report)

    run_report_eval.try_one(db_session, user, "EXAMPLE.NS", catcher, set())

    saved = (tmp_path / "EXAMPLE.NS.txt").read_text(encoding="utf-8")
    assert "Note: This section repeats what the company says about itself." in saved
    assert f"[1] {origin}\n    Annual report text: The Company makes springs." in saved
    # the lines of a footnote of our own numbers are not saved: the tables have them
    assert "Revenue, FY2026" not in saved

    # the same report, but no draft of the overview passed
    report.sections = []

    def build_without_overview(db, user, ticker):
        catcher.found.append(
            {"section": "overview", "rewrites_so_far": 0, "problem_count": 1, "problems": ["paragraph 1: europe (why)"]}
        )
        return report

    monkeypatch.setattr(run_report_eval.report_service, "build_report", build_without_overview)
    capsys.readouterr()

    counts = run_report_eval.try_one(db_session, user, "EXAMPLE.NS", catcher, set())

    printed = capsys.readouterr().out
    assert "overview     not in the report: no draft passed the checks" in printed
    assert "draft 1: paragraph 1: europe (why)" in printed
    assert counts["sections"] == 1 and counts["clean"] == 0


# 6. Every answer of the LLM is saved with the report, the refused drafts too: why a
#    draft was refused can only be understood next to its text. The eval puts its own
#    function in front of the app's for the time of one report, and takes it away again.
def test_every_answer_of_the_llm_is_saved(db_session, monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(run_report_eval, "OUTPUT_FOLDER", tmp_path)
    user = create_test_user(db_session)
    catcher = run_report_eval.ProblemCatcher()
    asked = []

    def fake_ask(db, user, messages, purpose):
        asked.append(purpose)
        return "Its debt looks zesty [S2]." if purpose == "report" else "Its debt is 10 crore [S2]."

    monkeypatch.setattr(run_report_eval.report_graph, "ask_for_text", fake_ask)

    def fake_build(db, user, ticker):
        # what the graph does: one draft, and one rewrite of it
        task = [("system", "rules"), ("human", "Section: Peer comparison\nTask: compare")]
        run_report_eval.report_graph.ask_for_text(db, user, task, "report")
        run_report_eval.report_graph.ask_for_text(db, user, task + [("ai", "x"), ("human", "note")], "report_rewrite")
        return fake_report()

    monkeypatch.setattr(run_report_eval.report_service, "build_report", fake_build)

    run_report_eval.try_one(db_session, user, "EXAMPLE.NS", catcher, set())

    saved = (tmp_path / "EXAMPLE.NS.txt").read_text(encoding="utf-8")
    assert "== Every answer of the LLM, in the order it was given ==" in saved
    assert "--- answer 1 | report | Section: Peer comparison\nIts debt looks zesty [S2]." in saved
    assert "--- answer 2 | report_rewrite | Section: Peer comparison\nIts debt is 10 crore [S2]." in saved
    # both calls went through to the app's function, and it is back in its place
    assert asked == ["report", "report_rewrite"]
    assert run_report_eval.report_graph.ask_for_text is fake_ask


# 7. The app's function is put back also when the report cannot be built
def test_the_llm_function_is_put_back_after_a_failed_report(db_session, monkeypatch, capsys):
    user = create_test_user(db_session)
    real = run_report_eval.report_graph.ask_for_text

    def failing_build(db, user, ticker):
        assert run_report_eval.report_graph.ask_for_text is not real
        raise RuntimeError("no data")

    monkeypatch.setattr(run_report_eval.report_service, "build_report", failing_build)

    run_report_eval.try_one(db_session, user, "EXAMPLE.NS", run_report_eval.ProblemCatcher(), set())

    assert run_report_eval.report_graph.ask_for_text is real


# 8. The section of a call is read from its task message
def test_section_title():
    messages = [("system", "rules"), ("human", "Section: Summary\nTask: sum up")]
    assert run_report_eval.section_title(messages) == "Section: Summary"
    assert run_report_eval.section_title([("system", "rules")]) == "Section: ?"


# 9. A report that breaks off has already paid for the calls made before: they are
#    counted and printed. A real run lost its network after two calls and showed $0.0000.
def test_the_calls_before_a_failure_are_counted(db_session, monkeypatch, capsys):
    from app.models.llm_usage import LLMUsage

    user = create_test_user(db_session)

    # a call of an earlier run: it is in the table, but it is not a cost of this report
    db_session.add(LLMUsage(
        organization_id=user.organization_id, user_id=user.id, model="fake-model",
        purpose="report", input_tokens=100, output_tokens=20, cost_usd=Decimal("0.0500"),
    ))
    db_session.commit()

    def failing_build(db, user, ticker):
        # what the app does for every call: the usage is saved at once
        for cost in ["0.0010", "0.0008"]:
            db.add(LLMUsage(
                organization_id=user.organization_id, user_id=user.id, model="fake-model",
                purpose="report", input_tokens=100, output_tokens=20, cost_usd=Decimal(cost),
            ))
        db.commit()
        raise RuntimeError("connection lost")

    monkeypatch.setattr(run_report_eval.report_service, "build_report", failing_build)

    counts = run_report_eval.try_one(db_session, user, "EXAMPLE.NS", run_report_eval.ProblemCatcher(), set())

    assert counts["cost"] == Decimal("0.0018")
    assert counts["sections"] == 0
    printed = capsys.readouterr().out
    assert "NO REPORT: RuntimeError: connection lost | 2 paid calls before that | $0.0018" in printed


# 6. The industry section: the sentences of the web pages are saved with the footnote
#    of their page, so a person can read every sentence of the section against the
#    sentence it was copied from.
def test_the_industry_is_saved_with_its_web_sentences(db_session, monkeypatch, tmp_path):
    monkeypatch.setattr(run_report_eval, "OUTPUT_FOLDER", tmp_path)
    user = create_test_user(db_session)
    origin = (
        'Web page "Sample widgets (test data)" (https://www.example.org/one), published or '
        "last updated on 2026-11-30 as the search service states it. Found by Tavily web "
        "search on 2026-12-30. Not checked by this app."
    )
    report = SimpleNamespace(
        company_name="Example Limited",
        sections=[
            SimpleNamespace(
                key="industry", title="Industry", text="The industry has over 600 makers [1].",
                removed_paragraphs=0, note="This section repeats what web pages say.",
            ),
        ],
        footnotes=[
            SimpleNamespace(
                number=1, origin=origin,
                lines=["Web page text: The industry has over 600 makers who meet a strict standard."],
            ),
        ],
        rewrites=0,
        missing=[],
    )
    monkeypatch.setattr(run_report_eval.report_service, "build_report", lambda db, user, ticker: report)

    run_report_eval.try_one(db_session, user, "EXAMPLE.NS", run_report_eval.ProblemCatcher(), set())

    saved = (tmp_path / "EXAMPLE.NS.txt").read_text(encoding="utf-8")
    assert "== Industry ==\nThe industry has over 600 makers [1]." in saved
    assert "Note: This section repeats what web pages say." in saved
    assert (
        f"[1] {origin}\n"
        "    Web page text: The industry has over 600 makers who meet a strict standard."
    ) in saved
