# This file finds the text for the "Industry" section of a report: sentences of web
# pages about the industry of the company, found by a web search.
# No LLM call happens here. One search costs one credit of the search service.
#
# Everything that comes back is untrusted: a page can be wrong, old or one-sided, and
# it can be written to mislead. So this file is strict about WHICH text may reach the
# LLM at all:
#   - only pages of a fixed list of sites,
#   - only pages with a date, at most one year old,
#   - only whole sentences that hold a number, each one a source of its own,
#   - no sentence that looks into the future, gives advice, quotes somebody, says "we"
#     or leans on the sentence in front of it ("This is up from ..."),
#   - no sentence that starts with praise, a ranking or a reason: the report copies a
#     sentence from its first word on, so such a sentence could never be used.
# What the LLM then writes from these sentences is checked again (see report_graph).

# 1. Imports
import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlsplit

from sqlalchemy.orm import Session

from app.core.config import settings
from app.integrations.web_search_client import SOURCE, WebSearchError, read_published_date
from app.models.company import Company
from app.models.user import User
from app.services import web_search_service
from app.services.report_check_service import (
    ADVICE_WORDS,
    FIRST_PERSON,
    FORECAST_WORDS,
    PRICE_TARGET,
    SHORT_FORM,
    WEB_START,
    Source,
    check_ranks,
    check_words,
    shortest_copy,
)
from app.services.report_overview_service import LOOKS_LIKE_A_TAG
from app.services.web_search_service import WebSearchLimitError

logger = logging.getLogger(__name__)


# 2. The sites whose pages may be used. A person chose them: public bodies, rating
#    agencies, news agencies and the business press. The search service is asked for
#    these sites only, and every link that comes back is checked against the list again.
#    A page of another site is never used, however well it fits.
TRUSTED_SITES = [
    # public bodies and international organisations
    "ibef.org", "pib.gov.in", "rbi.org.in", "niti.gov.in",
    "imf.org", "worldbank.org", "oecd.org", "iea.org",
    # rating agencies
    "crisil.com", "icra.in", "careratings.com", "spglobal.com", "fitchratings.com",
    # news agencies and the business press
    "reuters.com", "apnews.com", "cnbc.com",
    "economictimes.indiatimes.com", "business-standard.com", "livemint.com",
    "thehindubusinessline.com", "financialexpress.com", "moneycontrol.com",
]

# 3. Limits. They keep the section recent, and its cost small and fixed.
TIME_RANGE = "year"          # the search is asked for pages of the last year only
MAX_AGE_DAYS = 366           # and a page that is older than this is not used
MAX_PAGE_CHARS = 2000        # how much text of one page is read
MAX_NAME_CHARS = 80          # the name of an industry or a country in a search
MIN_WORDS = 8                # a shorter sentence says too little
MAX_WORDS = 60               # a longer one is a list or a broken page
MAX_SENTENCE_CHARS = 400
MAX_PIECES_PER_PAGE = 5      # so that one page does not fill the section
MAX_PIECES = 24              # at most this many sentences go to the LLM
MIN_PIECES = 3               # with fewer there is no section


# 4. One sentence of one web page
@dataclass
class IndustryPiece:
    text: str        # the sentence as the page prints it
    title: str       # the title of the page
    url: str         # the link of the page
    published: date  # the day the page was published or last updated


# 5. Everything the industry section is written from
@dataclass
class Industry:
    pieces: list[IndustryPiece] = field(default_factory=list)
    name: str = ""       # the industry as the market data names it ("Auto Parts")
    country: str = ""    # the country of the company; "" when it is not known
    searched_at: datetime | None = None
    source: str = ""     # the search service
    # why there are no pieces. Written by our code, shown in the report.
    missing: str = ""


# 6. The sentences for a missing industry section
NO_INDUSTRY = "Industry: not available, the market data names no industry for this company."
NOT_SET_UP = "Industry: not available, the web search is not set up."
NO_SEARCH = "Industry: not available, the web search could not be reached."
NO_SEARCHES_LEFT = "Industry: not available, the web search limit is used up."
NO_TEXT_FOUND = (
    "Industry: not available, the web search found too little recent text about the "
    "industry on the sites this app uses."
)


# 7. The searches. They are fixed: only the name of the industry and of the country go
#    into them, both from the market data, and both cut down to letters, digits and "&".
#    Nothing a user typed and nothing from a file goes into a search.
def clean_name(text: str | None) -> str:
    text = re.sub(r"[^A-Za-z0-9& ]+", " ", text or "")
    return " ".join(text.split())[:MAX_NAME_CHARS]


def build_queries(industry: str, country: str) -> list[str]:
    place = f" in {country}" if country else ""
    return [
        f"{industry} industry{place}",
        f"{industry} industry{place} size revenue production exports",
    ]


# 8. The trusted site a link belongs to, or "" when it belongs to none.
#    "www.ibef.org" belongs to "ibef.org"; "ibef.org.example.com" does not.
def site_of(url: str) -> str:
    try:
        parts = urlsplit(url)
    except ValueError:
        return ""
    if parts.scheme != "https":
        return ""
    host = (parts.hostname or "").lower()
    for site in TRUSTED_SITES:
        if host == site or host.endswith("." + site):
            return site
    return ""


#    A page that lists other pages (a topic, a tag, a search) mixes headlines about
#    many things: a real one held a line about property funds between two about IT.
LISTING_PARTS = (
    "/topic/", "/topics/", "/tag/", "/tags/", "/search", "/author/", "/category/",
    "/videos/", "/photos/",
)


def is_listing(url: str) -> bool:
    return any(part in url.lower() for part in LISTING_PARTS)


#    The link is shown to the reader in a footnote. A link with a space, a quote or a
#    bracket in it is not a plain link: the page is left out.
def is_plain_link(url: str) -> bool:
    return len(url) <= 300 and not re.search(r"[\s\"'<>()\[\]]", url)


# 9. The day a page was published, or None when the page must not be used:
#    no date, a date that cannot be read, a date in the future, or older than a year.
def page_day(result, today: date) -> date | None:
    published = read_published_date(result)
    if published is None:
        return None
    day = published.astimezone(timezone.utc).date()
    if day > today + timedelta(days=1):
        return None
    if day < today - timedelta(days=MAX_AGE_DAYS):
        return None
    return day


# 10. The title of a page, tidied. It is shown to the reader in a footnote and never
#     to the LLM. It is untrusted text: one line, no quotes, cut.
def clean_title(title: str) -> str:
    title = LOOKS_LIKE_A_TAG.sub(" ", title or "")
    title = re.sub(r"[\"\u201c\u201d<>]", " ", title)
    return " ".join(title.split())[:150]


# 11. The lines of running text of one page.
#     The search service joins the parts of a page with "[...]" and keeps the marks of
#     the page: "#" for a heading, "|" for a table, "-" for a point of a list.
CHUNK_BREAK = "[...]"
LIST_MARK = re.compile(r"^(?:[-*\u2022>]+|\d{1,2}[.)])\s+")


def page_lines(content: str) -> list[str]:
    lines = []
    for chunk in content.split(CHUNK_BREAK):
        for line in chunk.splitlines():
            line = line.replace("\\", " ").replace("**", "").replace("__", "").strip()
            # a heading or the row of a table is not running text
            if not line or line.startswith("#") or line.count("|") >= 2:
                continue
            line = LIST_MARK.sub("", line)
            # nothing in a page may look like one of our source tags ([S12])
            line = LOOKS_LIKE_A_TAG.sub(" ", line)
            lines.append(" ".join(line.split()))
    return lines


# 12. Cut a line into sentences: a full stop after a small letter or a digit, then a
#     capital, as the checks cut the text of the LLM. A web page also ends a sentence
#     with a name in capitals ("... according to ACMA. After the US, ..."), so a full
#     stop after two capitals ends one too; the full stops of "U.S." do not. The full
#     stop of a short form ("Pvt.", "Inc.") ends no sentence.
WEB_SENTENCE_BREAK = re.compile(
    r"(?:(?<=[a-z0-9%\]\)])|(?<=[A-Z]{2}))[.!?]\s+(?=[A-Z])"
)


def split_sentences(line: str) -> list[str]:
    sentences = []
    start = 0
    for match in WEB_SENTENCE_BREAK.finditer(line):
        if SHORT_FORM.search(line[:match.start()]):
            continue
        sentences.append(line[start:match.start() + 1].strip())
        start = match.end()
    sentences.append(line[start:].strip())
    return sentences


# 13. The years a sentence names: 2030, FY2030 and FY30 all give 2030
YEAR_NAMED = re.compile(r"\bFY\s?'?(\d{4}|\d{2})\b|\b((?:19|20)\d{2})\b", re.IGNORECASE)


def years_named(sentence: str) -> set[int]:
    years = set()
    for match in YEAR_NAMED.finditer(sentence):
        year = int(match.group(1) or match.group(2))
        if year < 100:
            year += 2000
        years.add(year)
    return years


# 14. May this sentence be shown to the LLM?
#     page_year: the year the page was published. A sentence about a later year is a
#     forecast, whatever words it uses.
QUOTE_MARKS = ('"', "\u201c", "\u201d")
#     Every sentence becomes a source of its own, so it must make sense alone. A
#     sentence that starts with one of these words speaks about the sentence in front
#     of it: "This represents a growth of 6.1 per cent" says nothing without it.
REFERS_BACK = frozenset(
    {
        "this", "that", "these", "those", "it", "its", "they", "their", "he", "she",
        "his", "her", "such", "however", "conversely", "yet", "but", "and", "also",
        "moreover", "furthermore", "meanwhile", "notably", "thus", "hence", "therefore",
        "so", "besides", "additionally", "similarly", "likewise", "instead", "otherwise",
        "nevertheless", "nonetheless", "despite", "against",
    }
)
#     The same holds for the first word behind a short opening: "In H1FY26, its imports
#     stood at $12.3 billion" does not say whose imports. An opening is short when its
#     comma stands within this many words.
OPENING_WORDS = 4


def leans_back(words: list[str]) -> bool:
    if words[0].strip(",").lower() in REFERS_BACK:
        return True
    for place in range(min(OPENING_WORDS, len(words) - 1)):
        if words[place].endswith(","):
            return words[place + 1].strip(",").lower() in REFERS_BACK
    return False


#     Can the sentence be copied without a word the section refuses? The report
#     copies a sentence from its first word on and may only stop early where a clause
#     ends (see check_copied), so every copy holds the words of the shortest one. When
#     these hold praise, a ranking, a judgement or a reason, no copy can pass: the
#     sentence is left out here, and the LLM is shown only sentences it can use.
def has_a_clean_copy(sentence: str) -> bool:
    source = Source("S1", WEB_START + sentence, "", untrusted=True)
    text = shortest_copy(sentence).rstrip(".") + " [S1]."
    if check_words(text, [source], describing=False):
        return False
    return not check_ranks(text, [source])


def is_usable(sentence: str, page_year: int) -> bool:
    words = sentence.split()
    if len(words) < MIN_WORDS or len(words) > MAX_WORDS:
        return False
    if len(sentence) > MAX_SENTENCE_CHARS:
        return False
    # a whole sentence: it starts with a capital letter or a digit and ends with a full
    # stop. A heading, a question and a part that was cut off are left out this way.
    if not (sentence[0].isupper() or sentence[0].isdigit()):
        return False
    if not sentence.endswith(".") or sentence.endswith("..."):
        return False
    # the section reports sizes, shares and counts: a sentence without a number is
    # left out. Praise and opinion mostly come without one.
    if not re.search(r"\d", sentence):
        return False
    if leans_back(words):
        return False
    # a link
    if "http" in sentence or "www." in sentence or "](" in sentence:
        return False
    # somebody's own words: an opinion, not a report
    if any(mark in sentence for mark in QUOTE_MARKS):
        return False
    if FIRST_PERSON.search(sentence):
        return False
    # the future, and advice
    if FORECAST_WORDS.search(sentence):
        return False
    if any(year > page_year for year in years_named(sentence)):
        return False
    if ADVICE_WORDS.search(sentence) or PRICE_TARGET.search(sentence):
        return False
    return has_a_clean_copy(sentence)


# 15. The sentences of one page that may be used, in the order of the page
def page_pieces(result, day: date) -> list[IndustryPiece]:
    title = clean_title(result.title)
    pieces = []
    for line in page_lines(result.content):
        for sentence in split_sentences(line):
            if not sentence or not is_usable(sentence, day.year):
                continue
            pieces.append(IndustryPiece(sentence, title, result.url, day))
    return pieces[:MAX_PIECES_PER_PAGE]


# 16. Choose the pieces from everything the searches gave. A page is used once, also
#     when two searches found it, and a sentence is used once, also when two pages
#     print it.
def choose_pieces(results: list, today: date) -> list[IndustryPiece]:
    pieces = []
    seen_pages = set()
    seen_sentences = set()
    for result in results:
        if result.url in seen_pages:
            continue
        seen_pages.add(result.url)
        if not site_of(result.url) or is_listing(result.url) or not is_plain_link(result.url):
            continue
        day = page_day(result, today)
        if day is None:
            continue
        for piece in page_pieces(result, day):
            same = piece.text.lower()
            if same in seen_sentences or len(pieces) >= MAX_PIECES:
                continue
            seen_sentences.add(same)
            pieces.append(piece)
    return pieces


# 17. Find the text for the industry section of one company, for one user.
#     The searches count against the web search limits of the user's organization
#     (see web_search_service). The section is extra: without it the report is still
#     written.
def find_industry(db: Session, user: User, company: Company) -> Industry:
    # 17a. what to search for
    name = clean_name(company.industry)
    if not name:
        return Industry(missing=NO_INDUSTRY)
    if not settings.tavily_api_key:
        return Industry(missing=NOT_SET_UP)
    country = clean_name(company.country)

    # 17b. the searches. When one fails, what the earlier ones found is still used.
    results = []
    reason = ""
    for query in build_queries(name, country):
        try:
            results += web_search_service.search(
                db, user, query, "general",
                domains=TRUSTED_SITES, time_range=TIME_RANGE, max_chars=MAX_PAGE_CHARS,
            )
        except WebSearchLimitError:
            reason = NO_SEARCHES_LEFT
            break
        except WebSearchError:
            logger.warning("industry search failed", extra={"data": {"company_id": company.id}})
            reason = NO_SEARCH
            break

    # 17c. the pieces, or the reason why there are none
    now = datetime.now(timezone.utc)
    pieces = choose_pieces(results, now.date())
    if len(pieces) < MIN_PIECES:
        return Industry(missing=reason or NO_TEXT_FOUND)
    return Industry(
        pieces=pieces, name=name, country=country, searched_at=now, source=SOURCE,
    )
