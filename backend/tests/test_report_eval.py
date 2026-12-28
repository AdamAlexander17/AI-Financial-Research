# Tests for the parts of the report eval that need no LLM (evals/run_report_eval.py).
# The eval itself calls the real LLM and is run by hand; here the report is a fake one.
import logging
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
        SimpleNamespace(key="summary", title="Summary", text="Revenue was 10 crore [1].", removed_paragraphs=0),
        SimpleNamespace(
            key="peers", title="Peer comparison", text="Its debt looks zesty and peppy [2].", removed_paragraphs=1
        ),
        SimpleNamespace(key="estimates", title="Estimates", text="", removed_paragraphs=0),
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
