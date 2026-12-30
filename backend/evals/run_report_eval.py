# Evaluation of the report writer on real companies.
# It builds one full report for every ticker given and prints what the checks found:
# the problems of each first draft, the rewrites, the removed paragraphs and the cost.
# It also prints the words of the report that no report had before, so that a person
# can read them: a new word that judges a number belongs on the list of the word check.
# The finished texts are saved in evals/output/, one file for each company, because
# whether a text reads well can only be judged by a person who reads it.
#
# THIS CALLS THE REAL LLM. One report costs about $0.005 (four or five calls). With an
# annual report linked to the company there is one more call for the business
# overview, and three small embeddings for the document search.
# IT ALSO SEARCHES THE REAL WEB: two searches for the industry section of every
# report (two credits of the search service, and one more LLM call for the section).
# The searches count against the web search limits of the user's organization.
# The market data comes from the same free source the app uses.
#
# Run it from the backend folder, with the tickers to try:
#     python -m evals.run_report_eval JAMNAAUTO.NS SBIN.NS AAPL

import logging
import re
import sys
import time
from decimal import Decimal
from pathlib import Path

from app.agents import report_graph
from app.core.database import SessionLocal
from app.models.llm_usage import LLMUsage
from app.models.user import User
from app.services import report_service
from app.services.report_check_service import KNOWN_WORDS, KNOWN_WORDS_FILE, count_words

# 1. The plain words are in app/services/report_known_words.txt (KNOWN_WORDS): the words
#    that earlier reports used and a person has read. The word check of the app uses
#    the same file. A word that is not in it is printed as "new".
#    The finished texts go into this folder (it is not committed).
OUTPUT_FOLDER = Path(__file__).parent / "output"


def save_texts(ticker: str, report, answers=()) -> Path:
    lines = [f"{report.company_name} ({ticker})", ""]
    for section in report.sections:
        lines += [f"== {section.title} ==", section.text or "(no text)", ""]
        if section.note:
            lines += [f"Note: {section.note}", ""]
    for footnote in report.footnotes:
        lines.append(f"[{footnote.number}] {footnote.origin}")
        # the pieces of the annual report and the sentences of the web pages are saved
        # with their footnote, so a person can read every sentence of the overview and
        # of the industry section against the text it cites
        if footnote.origin.startswith(("Annual report uploaded", "Web page ")):
            for line in footnote.lines:
                lines.append(f"    {line}")
    # every answer of the LLM, the refused drafts too. Here the text still has its
    # source tags ([S3]); the report above has footnote numbers ([3]).
    if answers:
        lines += ["", "== Every answer of the LLM, in the order it was given =="]
        for number, (purpose, title, text) in enumerate(answers, start=1):
            lines += ["", f"--- answer {number} | {purpose} | {title}", text or "(no text)"]
    OUTPUT_FOLDER.mkdir(exist_ok=True)
    path = OUTPUT_FOLDER / f"{ticker}.txt"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


# 1b. Which section a call to the LLM was for: the task message names it in its
#     first line, and it comes before any draft
def section_title(messages: list) -> str:
    for role, text in messages:
        if text.startswith("Section: "):
            return text.splitlines()[0]
    return "Section: ?"


# 2. The plain words of a text: small letters only. A word with a capital letter is a
#    name or the start of a sentence, and a word with a digit is a number; both are
#    left out, so no company name ends up in the list.
def plain_words(text: str) -> set[str]:
    return set(re.findall(r"(?<![A-Za-z0-9])[a-z]{2,}(?![A-Za-z0-9])", text))


# 3. The report writer logs one line when a section does not pass the checks.
#    This handler keeps those lines, so the eval can show them.
class ProblemCatcher(logging.Handler):
    def __init__(self):
        super().__init__()
        self.found = []

    def emit(self, record: logging.LogRecord) -> None:
        data = getattr(record, "data", None)
        if data and "problems" in data:
            self.found.append(data)


# 4. Build one report and print its result. Returns the counts for the totals.
def try_one(db, user: User, ticker: str, catcher: ProblemCatcher, known: set[str]) -> dict:
    counts = {"sections": 0, "clean": 0, "rewrites": 0, "removed": 0, "cost": Decimal("0"), "new": set()}

    # 4a. remember the last LLM call, so the calls of this report can be found
    last_id = db.query(LLMUsage.id).order_by(LLMUsage.id.desc()).limit(1).scalar() or 0
    catcher.found = []
    started = time.time()

    # 4b. keep every answer of the LLM, also the drafts that are refused. The reason
    #     of a refused draft can only be understood next to its text, and the log of
    #     the app holds the refused word only. The app itself is not changed: the
    #     function is put back as soon as the report is built.
    answers = []
    real_ask = report_graph.ask_for_text

    def keeping_ask(db, user, messages, purpose):
        text = real_ask(db, user, messages, purpose)
        answers.append((purpose, section_title(messages), text))
        return text

    #     the same function the route uses
    report_graph.ask_for_text = keeping_ask
    try:
        report = report_service.build_report(db, user, ticker)
        db.commit()
    except Exception as error:
        db.rollback()
        # the calls that were made before the failure are paid for, so they count.
        # A run that lost its network after two calls printed $0.0000 before this.
        paid = db.query(LLMUsage).filter(LLMUsage.id > last_id).all()
        counts["cost"] = sum((call.cost_usd for call in paid), Decimal("0"))
        print(f"\n=== {ticker} | NO REPORT: {type(error).__name__}: {error} | "
              f"{len(paid)} paid calls before that | ${counts['cost']:.4f}")
        return counts
    finally:
        report_graph.ask_for_text = real_ask
    seconds = time.time() - started

    # 4c. the LLM calls of this report and what they cost
    calls = db.query(LLMUsage).filter(LLMUsage.id > last_id).all()
    cost = sum((call.cost_usd for call in calls), Decimal("0"))
    counts["cost"] = cost
    counts["rewrites"] = report.rewrites

    #     the calls that wrote text, and the small embeddings of the document search
    written = [call for call in calls if call.purpose.startswith("report")]
    print(f"\n=== {ticker} | {report.company_name} | {seconds:.0f} s | {len(written)} LLM calls | "
          f"{len(calls) - len(written)} search embeddings | "
          f"{report.rewrites} rewrite rounds | ${cost:.4f}")

    # 4d. the words the source lines themselves say (the name of an item, a sector,
    #     a note of ours): the LLM may repeat them, so they are not new
    said = set()
    for footnote in report.footnotes:
        said |= plain_words(" ".join(footnote.lines).lower())

    # 4e. one line for each section that has a text
    for section in report.sections:
        failed = [data for data in catcher.found if data["section"] == section.key]
        if not section.text and not failed:
            continue  # this section was not written at all (no data for it)
        counts["sections"] += 1
        counts["removed"] += section.removed_paragraphs

        first_draft = [data for data in failed if data["rewrites_so_far"] == 0]
        if first_draft:
            result = f"first draft: {first_draft[0]['problem_count']} problems"
        else:
            result = "first draft: passed"
            counts["clean"] += 1
        print(f"  {section.key:<12} {count_words(section.text):>4} words | "
              f"removed paragraphs {section.removed_paragraphs} | {result}")

        # 4f. every refused draft of the section, with the reasons
        for data in failed:
            for line in data["problems"]:
                print(f"       draft {data['rewrites_so_far'] + 1}: {line}")

        counts["new"] |= plain_words(section.text) - known - said

    # 4g. a section that was written but is not in the report: nothing of its text
    #     passed and it has no table (the business overview). Its drafts are shown too.
    shown = {section.key for section in report.sections}
    for key in sorted({data["section"] for data in catcher.found} - shown):
        counts["sections"] += 1
        print(f"  {key:<12} not in the report: no draft passed the checks")
        for data in catcher.found:
            if data["section"] != key:
                continue
            for line in data["problems"]:
                print(f"       draft {data['rewrites_so_far'] + 1}: {line}")

    if report.missing:
        print(f"  missing: {report.missing}")
    if counts["new"]:
        print(f"  new words: {sorted(counts['new'])}")
    print(f"  text saved in: {save_texts(ticker, report, answers)}")
    return counts


# 5. Try every ticker, then print the totals
def main(tickers: list[str]) -> None:
    # 5a. catch the "did not pass the checks" lines of the report writer
    catcher = ProblemCatcher()
    writer_log = logging.getLogger("app.agents.report_graph")
    writer_log.setLevel(logging.INFO)
    writer_log.addHandler(catcher)

    known = set(KNOWN_WORDS)
    totals = []

    db = SessionLocal()
    try:
        # 5b. the reports are built as the first user of the database
        user = db.query(User).order_by(User.id).first()
        if user is None:
            print("There is no user in the database: register one first")
            return
        for ticker in tickers:
            totals.append(try_one(db, user, ticker, catcher, known))
    finally:
        db.close()
        writer_log.removeHandler(catcher)

    # 5c. the totals
    sections = sum(one["sections"] for one in totals)
    new_words = set()
    for one in totals:
        new_words |= one["new"]
    print()
    print(f"Reports tried:                 {len(tickers)}")
    print(f"Sections written:              {sections}")
    print(f"First draft passed the checks: {sum(one['clean'] for one in totals)} of {sections}")
    print(f"Rewrite rounds:                {sum(one['rewrites'] for one in totals)}")
    print(f"Paragraphs removed:            {sum(one['removed'] for one in totals)}")
    print(f"Cost:                          ${sum((one['cost'] for one in totals), Decimal('0')):.4f}")
    print(f"New words to read:             {len(new_words)}")
    if new_words:
        print("  Read them. A word that judges, explains or predicts goes on the list of the")
        print("  word check (report_check_service.py); a harmless one goes into")
        print(f"  {KNOWN_WORDS_FILE.name}.")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python -m evals.run_report_eval <ticker> [<ticker> ...]")
    else:
        main(sys.argv[1:])
