# This file finds the text for the "Industry" section of a report: sentences of web
# pages about the industry of the company, found by a web search.
# No LLM call happens here. One search costs one credit of the search service.
#
# Everything that comes back is untrusted: a page can be wrong, old or one-sided, and
# it can be written to mislead. So this file is strict about WHICH text may reach the
# LLM at all:
#   - only for a company of a country this app has a list of sites for,
#   - only pages of that list and of the sites that write about the whole world,
#   - only pages with a date, at most one year old; no file, no paid announcement,
#     and no page whose title or link names a year long before its date,
#   - from a site that writes about the whole world, only a sentence that names the
#     country of the company or the world,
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
#
#    A site belongs to one country or to none. A site of a country writes about that
#    country unless it says otherwise: "Total electronics exports have reached USD
#    45.59 billion" on an Indian site means the exports of India. A real search for
#    Apple, a company of the United States, came back with such sentences. So the
#    sites of a country are used only for a company of that country, and a company of
#    a country without a list gets no industry section.
#    Only India has a list so far. For the United States eight sites were tried with
#    real searches (Apple, JPMorgan Chase; 31 Dec 2026): the public bodies came back as
#    tables, spreadsheets and old PDF files, and the rest gave no sentence about the
#    industry. A list is added here when real searches show that it gives usable text.
WORLD_SITES = [
    # international organisations
    "imf.org", "worldbank.org", "oecd.org", "iea.org",
    # rating agencies
    "spglobal.com", "fitchratings.com",
    # news agencies
    "reuters.com", "apnews.com",
]
COUNTRY_SITES = {
    "India": [
        # public bodies
        "ibef.org", "pib.gov.in", "rbi.org.in", "niti.gov.in",
        # rating agencies
        "crisil.com", "icra.in", "careratings.com",
        # the business press
        "economictimes.indiatimes.com", "business-standard.com", "livemint.com",
        "thehindubusinessline.com", "financialexpress.com", "moneycontrol.com",
    ],
}
#    Every site of the lists above
TRUSTED_SITES = WORLD_SITES + [site for sites in COUNTRY_SITES.values() for site in sites]


#    The sites for a company of this country: the world sites and its own.
#    No list for the country: no sites at all.
def sites_for(country: str) -> list[str]:
    if country not in COUNTRY_SITES:
        return []
    return WORLD_SITES + COUNTRY_SITES[country]


# 2b. The words a sentence names a country with, and the words for the whole world.
#     A sentence of a world site is used only when it names the country of the company
#     or the world: "The industry employs 5 million people" on such a site can mean any
#     country. A country that is not in this table is known by its own name only.
COUNTRY_WORDS = {
    "India": ["India", "Indian"],
}
WORLD_WORDS = re.compile(r"\b(?:global|globally|worldwide|world)\b", re.IGNORECASE)


def names_place(sentence: str, country: str) -> bool:
    if WORLD_WORDS.search(sentence):
        return True
    for word in COUNTRY_WORDS.get(country, [country]):
        # a whole word with its capital letter: "India's" and "Indian", not "Indiana"
        if re.search(r"(?<![A-Za-z])" + re.escape(word) + r"(?![a-z])", sentence):
            return True
    return False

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
OLD_YEARS = 3                # the newest year of a sentence may lie this far back


# 4. One sentence of one web page
@dataclass
class IndustryPiece:
    text: str        # the sentence as the page prints it (without an empty opening)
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
NO_COUNTRY = "Industry: not available, the market data names no country for this company."
#     the country is put in by code: letters, digits, "&" and spaces only (clean_name)
NO_SITES = "Industry: not available, this app has no list of trusted sites for companies of {country} yet."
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


#    The market data names some industries in two parts: "Banks - Regional", "Drug
#    Manufacturers - Specialty & Generic". A real search for "Banks Regional industry in
#    India" found pages about regional rural banks, which State Bank of India is not.
#    The first part is the industry, so only that part is searched for. A leading
#    "Other" says nothing either ("Other Industrial Metals & Mining").
def search_name(industry: str | None) -> str:
    main = (industry or "").split(" - ")[0].strip()
    main = re.sub(r"^Other\s+", "", main)
    return clean_name(main)


def build_queries(industry: str, country: str) -> list[str]:
    place = f" in {country}" if country else ""
    return [
        f"{industry} industry{place}",
        f"{industry} industry{place} size revenue production exports",
    ]


# 8. The trusted site a link belongs to, or "" when it belongs to none.
#    "www.ibef.org" belongs to "ibef.org"; "ibef.org.example.com" does not.
#    sites: the list to look in; without one, every trusted site.
def site_of(url: str, sites: list[str] | None = None) -> str:
    if sites is None:
        sites = TRUSTED_SITES
    try:
        parts = urlsplit(url)
    except ValueError:
        return ""
    if parts.scheme != "https":
        return ""
    host = (parts.hostname or "").lower()
    for site in sites:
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


#    A file is not a page: a PDF or a spreadsheet comes back as broken lines, and the
#    date the search service gives for it is often wrong. A Federal Reserve report of
#    1997 came back dated 2026 (a real search).
FILE_ENDINGS = (".pdf", ".xls", ".xlsx", ".csv", ".doc", ".docx", ".ppt", ".pptx")


def is_file(url: str, title: str) -> bool:
    try:
        path = urlsplit(url).path.lower()
    except ValueError:
        return True
    if path.endswith(FILE_ENDINGS) or "/downloadpdf/" in path:
        return True
    return (title or "").strip().upper().startswith("[PDF]")


#    An announcement that somebody paid for is not a report of the site: a real search
#    found a company's own press release on the site of a news agency.
PAID_PARTS = (
    "apnews.com/press-release/", "/press-releases-ani/", "/brand-stories/", "/brand-post/",
    "/brand-connect/", "/brandhub/", "/sponsored", "/advertorial", "/partner-content",
    # Not proven to be paid: a real text about banks cited a page of this part of the
    # site, and whether a company pays for the pages there could not be found out.
    # In doubt the page is left out. Only this site: "/focus/" is a usual word in a link.
    "livemint.com/focus/",
)


def is_paid(url: str) -> bool:
    return any(part in url.lower() for part in PAID_PARTS)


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


# 9b. A page whose title or link names a year long before its date is an old page
#     with a wrong date. The search service dated a report "2026-11-08" whose title
#     says "... 2009 Concerns ...", and one "2026-11-10" whose link ends with
#     "-14-10-2024" (real searches). The year before the date is still fine: a page of
#     January writes about the year that just ended.
YEAR_IN_LINK = re.compile(r"(?<![0-9A-Za-z])((?:19|20)\d{2})(?![0-9A-Za-z])")


def names_an_old_year(title: str, url: str, page_year: int) -> bool:
    years = years_named(title or "")
    years |= {int(year) for year in YEAR_IN_LINK.findall(url or "")}
    return bool(years) and max(years) < page_year - 1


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


# 13b. An opening that only announces the sentence says nothing about the industry:
#      "To give context, India's IT services segment is ...". The report copies a
#      sentence from its first word on, so the opening would be copied too: a real
#      report started its industry section with "To give context,". It is cut off
#      here, and the first letter of what is left is written as a capital. This is the
#      one place where a sentence is not kept exactly as its page prints it.
EMPTY_OPENINGS = (
    "to give context", "for context", "to put this in context", "to put it in context",
    "to put this in perspective", "to put it in perspective",
    "to put things in perspective", "in fact", "indeed", "overall", "notably",
)


def without_opening(sentence: str) -> str:
    start = sentence.lower()
    for opening in EMPTY_OPENINGS:
        if start.startswith(opening + ", "):
            rest = sentence[len(opening) + 2:].strip()
            return rest[:1].upper() + rest[1:]
    return sentence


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
#     The same holds for a short opening and for the first word behind it: "In
#     H1FY26, its imports stood at $12.3 billion" does not say whose imports, and
#     "Within it, the segment is estimated at $15.32 billion" does not say within what
#     (both from real pages). An opening is short when its comma stands within this
#     many words.
OPENING_WORDS = 4


def leans_back(words: list[str]) -> bool:
    if words[0].strip(",").lower() in REFERS_BACK:
        return True
    for place in range(min(OPENING_WORDS, len(words) - 1)):
        if words[place].endswith(","):
            # every word of the opening, and the first word behind its comma
            checked = words[:place + 2]
            return any(word.strip(",").lower() in REFERS_BACK for word in checked)
    return False


#     "The company operates nine manufacturing facilities" on a page about one firm:
#     copied into a report, a reader takes it for the company of the report (a real
#     page about another drug maker, found for Sun Pharma). A sentence that speaks of
#     one company in such words is left out. Many companies ("the banks") are fine.
ONE_COMPANY = re.compile(
    r"\bthe (?:company|firm|bank|lender|group|automaker|carmaker|drugmaker|insurer|"
    r"startup|conglomerate|retailer|airline)(?:'s|\u2019s)?(?![A-Za-z])",
    re.IGNORECASE,
)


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
    if leans_back(words) or ONE_COMPANY.search(sentence):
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
    years = years_named(sentence)
    if any(year > page_year for year in years):
        return False
    # old numbers: the newest year the sentence names lies long back. Such a sentence
    # comes from an old page with a new date, or looks back at history.
    if years and max(years) < page_year - OLD_YEARS:
        return False
    if ADVICE_WORDS.search(sentence) or PRICE_TARGET.search(sentence):
        return False
    return has_a_clean_copy(sentence)


# 15. The sentences of one page that may be used, in the order of the page.
#     must_name: the country of the company, when the page is of a site that writes
#     about the whole world. Then a sentence must name that country or the world
#     (see names_place). None: the page is of a site of the company's own country.
def page_pieces(result, day: date, must_name: str | None = None) -> list[IndustryPiece]:
    title = clean_title(result.title)
    pieces = []
    for line in page_lines(result.content):
        for sentence in split_sentences(line):
            sentence = without_opening(sentence)
            if not sentence or not is_usable(sentence, day.year):
                continue
            if must_name is not None and not names_place(sentence, must_name):
                continue
            pieces.append(IndustryPiece(sentence, title, result.url, day))
    return pieces[:MAX_PIECES_PER_PAGE]


# 16. Choose the pieces from everything the searches gave. A page is used once, also
#     when two searches found it, and a sentence is used once, also when two pages
#     print it.
#     country: the country of the company. Only its own sites and the world sites
#     are used, and a sentence of a world site must name the country or the world.
#     A country without a list of sites gives nothing.
def choose_pieces(results: list, today: date, country: str = "") -> list[IndustryPiece]:
    sites = sites_for(country)
    own_sites = COUNTRY_SITES.get(country, [])
    pieces = []
    seen_pages = set()
    seen_sentences = set()
    for result in results:
        if result.url in seen_pages:
            continue
        seen_pages.add(result.url)
        site = site_of(result.url, sites)
        if not site or is_listing(result.url) or not is_plain_link(result.url):
            continue
        if is_file(result.url, result.title) or is_paid(result.url):
            continue
        day = page_day(result, today)
        if day is None or names_an_old_year(result.title, result.url, day.year):
            continue
        must_name = None if site in own_sites else country
        for piece in page_pieces(result, day, must_name):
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
    name = search_name(company.industry)
    if not name:
        return Industry(missing=NO_INDUSTRY)
    if not settings.tavily_api_key:
        return Industry(missing=NOT_SET_UP)
    country = clean_name(company.country)
    if not country:
        return Industry(missing=NO_COUNTRY)
    sites = sites_for(country)
    if not sites:
        return Industry(missing=NO_SITES.format(country=country))

    # 17b. the searches. When one fails, what the earlier ones found is still used.
    results = []
    reason = ""
    for query in build_queries(name, country):
        try:
            results += web_search_service.search(
                db, user, query, "general",
                domains=sites, time_range=TIME_RANGE, max_chars=MAX_PAGE_CHARS,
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
    pieces = choose_pieces(results, now.date(), country)
    if len(pieces) < MIN_PIECES:
        return Industry(missing=reason or NO_TEXT_FOUND)
    return Industry(
        pieces=pieces, name=name, country=country, searched_at=now, source=SOURCE,
    )
