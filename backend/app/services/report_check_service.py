# This file checks the text written by the LLM for a report.
# Every number in the text must be found in a source that the text cites.
# Nothing here calls the LLM: it is plain code, so the result is always the same.

# 1. Imports
import re
from dataclasses import dataclass
from pathlib import Path
from decimal import Decimal


# 2. One source the writer may use: a line of numbers from our code,
#    or a piece of text from a document or a web page
@dataclass
class Source:
    tag: str     # "S1", "S2", ... the LLM writes it as [S1]
    text: str    # what the LLM is shown
    origin: str  # where it comes from, shown in the source list of the report
    # What the line is about. Empty for a line that is not about one item, such as a note.
    # The name check uses them: a number may only be cited for the item and the company
    # its line is about.
    item: str = ""  # "revenue", "net_margin_pct", "pe", ... (see ITEM_NAMES)
    who: str = ""   # the name of a peer company, or "median"; empty for the company itself
    # Proper names that stand in this line: the company, its sector, its industry.
    # The word checks leave them alone (see hide_names).
    names: tuple = ()
    # True for text that was copied from an uploaded document or a web page. Our own
    # code did not write it, so it is untrusted: a word of it never makes a judging
    # word, a reason or a forecast allowed (see check_words), and a sentence that
    # cites it is checked word by word (see check_grounded).
    untrusted: bool = False


# 3. One thing the check did not accept
@dataclass
class Problem:
    paragraph: int  # which paragraph of the text (0 is the first)
    number: str     # the number as the LLM wrote it
    reason: str     # why it was not accepted


# 4. Patterns
#    a date like 2026-03-31
DATE_PATTERN = re.compile(r"\d{4}-\d{2}-\d{2}")
#    a number like 5, 12.5 or 2,270.12. It ends with a digit: the comma behind
#    "in FY2025, and" is not part of the number. With the comma, "2025," was not seen
#    as a year, and the year check refused a right sentence (found 30 Dec 2026).
NUMBER_PATTERN = re.compile(r"\d(?:[\d,]*\d)?(?:\.\d+)?")


# 5. Find every date and every number in a text, as they are written
def find_numbers(text: str) -> list[str]:
    # 5a. Dates first, so 2026-03-31 stays one piece
    #     and is not read as the numbers 2026, 03 and 31
    dates = DATE_PATTERN.findall(text)
    without_dates = DATE_PATTERN.sub(" ", text)

    # 5b. Then the plain numbers in what is left
    numbers = NUMBER_PATTERN.findall(without_dates)
    return dates + numbers


# 5c. The same, in reading order and with the place of each: a list of (position, written)
ORDERED_NUMBERS = re.compile(DATE_PATTERN.pattern + "|" + NUMBER_PATTERN.pattern)


def numbers_in_order(text: str) -> list[tuple[int, str]]:
    return [(match.start(), match.group()) for match in ORDERED_NUMBERS.finditer(text)]


# 6. Turn a written number into a value that can be compared
def number_key(written: str):
    # 6a. A date is compared as it is written
    if DATE_PATTERN.fullmatch(written):
        return written

    # 6b. A number is compared by its value: "2,270.120" and "2270.12" are equal
    return Decimal(written.replace(",", ""))




# 7. Patterns for the source tags
#    one tag: [S1], or several in one bracket: [S1, S2]
ONE_TAG = r"\[S\d+(?:\s*,\s*S\d+)*\]"
#    tags that stand together are one group: [S1][S2], [S1], [S2] or [S1] and [S2]
TAG_GROUP = re.compile(ONE_TAG + r"(?:(?:\s*,\s*|\s+and\s+|\s*)" + ONE_TAG + r")*")
#    the name inside a tag: S1
TAG_NAME = re.compile(r"S\d+")


# 8. Every number that one source allows
def allowed_keys(source: Source) -> set:
    keys = set()
    for written in find_numbers(source.text):
        keys.add(number_key(written))

        # a date also allows its year: "2026-03-31" lets the writer say "FY2026"
        if DATE_PATTERN.fullmatch(written):
            keys.add(Decimal(written[:4]))
    return keys


# 9. Cut a text into paragraphs: one per line, empty lines are dropped
def split_paragraphs(text: str) -> list[str]:
    paragraphs = []
    for line in text.split("\n"):
        if line.strip():
            paragraphs.append(line.strip())
    return paragraphs


# 10. Cut a paragraph into claims.
#     A claim is the text in front of a group of tags, together with those tags.
#     "Revenue was 10 [S1] and profit 2 [S2]." gives two claims.
def split_claims(paragraph: str) -> list[tuple[str, list[str]]]:
    claims = []
    start = 0
    for group in TAG_GROUP.finditer(paragraph):
        # 10a. The text from the end of the last group up to this group
        claim_text = paragraph[start:group.start()]
        # 10b. The tag names inside this group
        tags = TAG_NAME.findall(group.group())
        claims.append((claim_text, tags))
        start = group.end()

    # 10c. The text after the last tag has no source at all
    claims.append((paragraph[start:], []))
    return claims


# 11. The check: every number must be in a source that its claim cites
def check_text(text: str, sources: list[Source]) -> list[Problem]:
    # 11a. Find a source quickly by its tag
    by_tag = {}
    for source in sources:
        by_tag[source.tag] = source

    problems = []
    for index, paragraph in enumerate(split_paragraphs(text)):
        for claim_text, tags in split_claims(paragraph):
            # 11b. Collect the numbers that the cited sources allow.
            #      A tag that we never gave to the LLM is a problem by itself.
            allowed = set()
            for tag in tags:
                if tag not in by_tag:
                    problems.append(Problem(index, tag, "this source tag does not exist"))
                    continue
                allowed = allowed | allowed_keys(by_tag[tag])

            # 11c. Check every number of the claim
            for written in find_numbers(claim_text):
                if not tags:
                    problems.append(Problem(index, written, "no source tag after this number"))
                elif number_key(written) not in allowed:
                    problems.append(Problem(index, written, "not found in the cited sources"))
    return problems

# ---------------------------------------------------------------------------
# Two more checks. Like the number check they are plain code, no LLM.
# ---------------------------------------------------------------------------

# 11d. Names are not words. A company called "Peak Resorts Limited" or an industry
#      called "Home Improvement Retail" must not be read as "peak" or "improvement".
#      These are the names we know: the peers, the company, its sector and industry.
def known_names(sources) -> list[str]:
    names = set()
    for source in sources:
        if source.who and source.who != "median":
            names.add(source.who)
        for name in source.names:
            if name:
                names.add(name)
    # a name is often written without its last word: "Peak Resorts"
    for name in list(names):
        words = name.split()
        if len(words) >= 3:
            names.add(" ".join(words[:-1]))
    # the longest first, so a short name does not cut a long one in two
    return sorted(names, key=len, reverse=True)


# 11e. Cover every known name with # signs before words are looked for.
#      The text keeps its length, so every position in it stays the same.
def hide_names(text: str, sources) -> str:
    for name in known_names(sources):
        text = re.sub(
            re.escape(name), lambda match: "#" * len(match.group()), text, flags=re.IGNORECASE
        )
    return text


# 12. A problem about the whole text, not about one paragraph, has this paragraph number
WHOLE_TEXT = -1


# 13. Count the words of a text. The source tags are not words.
def count_words(text: str) -> int:
    return len(TAG_GROUP.sub(" ", text).split())


# 14. Is the text too long? A little over the limit is let through.
LENGTH_SLACK_PCT = 10


def check_length(text: str, max_words: int) -> list[Problem]:
    words = count_words(text)
    allowed = max_words + max_words * LENGTH_SLACK_PCT // 100
    if words <= allowed:
        return []
    return [Problem(WHOLE_TEXT, f"{words} words", f"too long: the limit is {max_words} words")]


# 15. Words that compare two numbers, grouped by what they say.
#     The number check cannot see a wrong comparison: "19.94 is above 24.89" has two
#     correct numbers. So the LLM may use these words only when it cites a line in which
#     our own code made the comparison, and the line must say the same thing.
UP = "up"
DOWN = "down"
SAME = "same"
OTHER = "other"    # compares, but the direction depends on the item ("improved")
TOP = "top"
BOTTOM = "bottom"

COMPARE_WORDS = [
    (UP, r"above|higher|greater|larger|more than|exceed\w*|surpass\w*|rose|ris(?:e|es|ing)|"
         r"increas\w*|grew|grow(?:s|ing)?|climb\w*|jump\w*|gained|expand\w*|widen\w*|"
         r"lengthen\w*|up (?:from|by|to)|"
         # found later: none of these was on the list, so "revenue surged" passed
         r"surg\w*|soar\w*|spik\w*|rall(?:y|ied|ies|ying)|accelerat\w*|outpac\w*|"
         r"pick(?:ed|s|ing)? up|(?:edg|mov|tick)(?:ed|es|ing) up|went up|uptick|upturn|"
         r"ahead of|premium"),
    (DOWN, r"below|lower|smaller|less than|fell|fall(?:s|ing|en)?|decreas\w*|declin\w*|"
           r"drop(?:s|ped|ping)?|shrank|shrink\w*|eased|slipped|shorten\w*|narrow\w*|"
           r"contract(?:ed|ing)|reduc\w*|down (?:from|by|to)|"
           r"slow(?:ed|s|ing|er|down)?|plung\w*|tumbl\w*|slump\w*|dip(?:ped|s|ping)?|"
           r"slid(?:e|es|ing)?|sank|sink(?:s|ing)?|soften\w*|deceler\w*|retreat\w*|"
           r"(?:edg|mov|tick)(?:ed|es|ing) down|went down|downturn|behind|discount"),
    (SAME, r"unchanged|did not change|equal to|the same as|flat|stable|steady|"
           r"in line with|on par with|similar to|comparable to|close to"),
    (OTHER, r"improv\w*|worsen\w*|deteriorat\w*|recover\w*|rebound\w*|strengthen\w*|"
            r"weaken\w*|stronger|weaker|outperform\w*|underperform\w*|lagg(?:ed|ing)|"
            r"trail(?:ed|ing|s)|fluctuat\w*|volatil\w*|swung|swing\w*|revers\w*|bounc\w*|"
            r"turn(?:ed|s|ing)? (?:positive|negative)"),
    (TOP, r"highest|largest|biggest|peak\w*|best|leading|leader"),
    (BOTTOM, r"lowest|smallest|worst|laggard"),
]

#     The same list as ready patterns. \b keeps "growth" from being read as "grow".
COMPARE_PATTERNS = []
for kind, words in COMPARE_WORDS:
    COMPARE_PATTERNS.append((kind, re.compile(r"\b(?:" + words + r")\b", re.IGNORECASE)))


# 16. Find the comparing words in a text: the word as written and its kind
def find_compare_words(text: str) -> list[tuple[str, str]]:
    found = []
    for kind, pattern in COMPARE_PATTERNS:
        for written in pattern.findall(text):
            if (written.lower(), kind) not in found:
                found.append((written.lower(), kind))
    return found


# 17. The comparison lines that report_material_service writes, and what each one says.
#     "Change: Revenue rose from A to B", "Comparison: P/E of X, A, is below ...".
CHANGE_START = "Change:"
COMPARISON_START = "Comparison:"
ORDER_START = "Order by "
LINE_SAYS = [
    (" rose from ", UP),
    (" fell from ", DOWN),
    (" did not change from ", SAME),
    (" is above ", UP),
    (" is below ", DOWN),
    (" is equal to ", SAME),
]


def line_says(source: Source) -> set:
    said = set()
    if not source.text.startswith((CHANGE_START, COMPARISON_START)):
        return said
    for words, kind in LINE_SAYS:
        if words in source.text:
            said.add(kind)
    return said


# 18. Read an Order line: the names and values, highest first.
#     "Order by P/E, highest first: A Limited 34.82; B Limited 14.90"
def order_entries(source: Source) -> list[tuple[str, Decimal]]:
    entries = []
    listed = source.text.split(": ", 1)[1]
    for entry in listed.split("; "):
        numbers = NUMBER_PATTERN.findall(entry)
        if not numbers:
            continue
        # the value is the last number of the entry (a name can hold a number too)
        written = numbers[-1]
        name = entry[: entry.rfind(written)].strip(" -")
        entries.append((name, number_key(written)))
    return entries


# 19. Does a claim give this value of an Order line?
#     "highest" is checked by the number, not by the company name: two companies can
#     share a word of their name ("Tata Motors", "Tata Steel"), a number is exact.
def claim_gives_value(claim_text: str, value: Decimal) -> bool:
    for written in find_numbers(claim_text):
        if number_key(written) == value:
            return True
    return False


# 20. The reasons a comparison is not accepted
NO_COMPARE_LINE = "no Change or Comparison line is cited right after this word"
OTHER_DIRECTION = "the cited Change or Comparison line does not say this"
TWO_DIRECTIONS = (
    "words of two directions stand in front of one tag; put the tag of each Change or "
    "Comparison line right after its own word"
)
NO_ORDER_LINE = "no Order line is cited right after this word"
NOT_AT_THAT_END = (
    "the number of the first (highest) or last (lowest) company of the cited Order line "
    "is not given with this word"
)


# 21. The check: a comparing word must be backed by a comparison line of our own code
def check_comparisons(text: str, sources: list[Source]) -> list[Problem]:
    # a name is not a comparing word: "Peak Resorts Limited" does not say "highest"
    text = hide_names(text, sources)

    by_tag = {}
    for source in sources:
        by_tag[source.tag] = source

    problems = []
    for index, paragraph in enumerate(split_paragraphs(text)):
        for claim_text, tags in split_claims(paragraph):
            words = find_compare_words(claim_text)
            if not words:
                continue

            # 21a. What every cited line says, and the orders
            lines_said = []
            orders = []
            for tag in tags:
                source = by_tag.get(tag)
                if source is None:
                    continue
                if source.text.startswith(ORDER_START):
                    orders.append(order_entries(source))
                if source.text.startswith((CHANGE_START, COMPARISON_START)):
                    lines_said.append(line_says(source))

            # 21a2. The directions the claim itself speaks of. With "above X but below Y
            #       [S1][S2]" nobody can tell which line backs which word, so a claim
            #       may speak of one direction only.
            directions = set()
            for written, kind in words:
                if kind in (UP, DOWN, SAME):
                    directions.add(kind)

            # 21b. Every comparing word of the claim
            for written, kind in words:
                if kind in (TOP, BOTTOM):
                    # "highest" needs an Order line and the value of its first entry,
                    # "lowest" the value of its last entry
                    if not orders:
                        problems.append(Problem(index, written, NO_ORDER_LINE))
                        continue
                    backed = False
                    for entries in orders:
                        if not entries:
                            continue
                        name, value = entries[0] if kind == TOP else entries[-1]
                        if claim_gives_value(claim_text, value):
                            backed = True
                    if not backed:
                        problems.append(Problem(index, written, NOT_AT_THAT_END))
                elif not lines_said:
                    problems.append(Problem(index, written, NO_COMPARE_LINE))
                elif kind == OTHER:
                    # "improved": a comparison line is cited, the direction is not checked
                    continue
                elif len(directions) > 1:
                    problems.append(Problem(index, written, TWO_DIRECTIONS))
                else:
                    # every cited line must say it, not just one of them
                    for said in lines_said:
                        if kind not in said:
                            problems.append(Problem(index, written, OTHER_DIRECTION))
                            break
    return problems


# ---------------------------------------------------------------------------
# The name check: a number may only be cited for the item and the company that
# its source line is about. Without it, "Net profit was 2,611.59 crore [S8]"
# passes when S8 is the revenue line: the number is right, the name is wrong.
# ---------------------------------------------------------------------------

# 22. Every item a source line can be about: the name shown to the LLM in a rewrite
#     note, and the ways the item may be named in a sentence.
#     The keys are the "item" of a Source (set in report_material_service).
#     (?! ...) means "not followed by": "revenue" is not the name of "revenue growth".
ITEM_NAMES = {
    "revenue": ("Revenue", r"revenues?(?! growth)|sales(?! growth)|turnover"),
    "ebitda": ("EBITDA", r"ebitda(?! (?:and net )?margin)"),
    "net_income": (
        "Net income",
        r"net (?:income|profit)(?! margin)|profit after tax|earnings(?! per| multiple)",
    ),
    "free_cash_flow": ("Free cash flow", r"free cash flow|fcf"),
    "revenue_growth_pct": ("Revenue growth", r"growth|grew|grow(?:s|ing)?"),
    "ebitda_margin_pct": ("EBITDA margin", r"ebitda (?:and net )?margins?"),
    "net_margin_pct": ("Net margin", r"net (?:profit )?margins?"),
    "roe_pct": ("ROE", r"roe|return on equity"),
    "roce_pct": (
        "ROCE on reported profit",
        r"roce(?! before)|return on capital employed(?! before)",
    ),
    "roce_before_exceptional_pct": (
        "ROCE before exceptional items",
        r"(?:roce|return on capital employed) before exceptional",
    ),
    "roa_pct": ("Return on assets", r"roa|return on assets"),
    "debt_to_equity": ("Debt to equity ratio", r"debt[- ]to[- ]equity|d/e"),
    "debtor_days": ("Debtor days", r"debtor days|receivables? days"),
    "inventory_days": ("Inventory days", r"inventory days"),
    "days_payable": ("Days payable", r"days payable|payables? days|creditor days"),
    "cash_conversion_cycle": ("Cash conversion cycle", r"cash conversion cycle"),
    "working_capital_days": ("Working capital days", r"working capital days"),
    "market_cap": ("Market cap", r"market cap\w*|market value"),
    "pe": ("P/E", r"p/e|price[- ]to[- ]earnings|earnings multiple"),
    "trailing_pe": ("Trailing P/E", r"trailing"),
    "share_price": (
        "Share price",
        r"share price|stock price|shares? (?:traded|closed|stood)|traded at|closed at|priced at",
    ),
    "week52_high": ("52 week high", r"52[- ]week high|high"),
    "week52_low": ("52 week low", r"52[- ]week low|low"),
    "eps": ("EPS", r"eps|earnings per share"),
    # the ratios of a bank (printed in its annual report)
    "gross_npa_pct": (
        "Gross NPA ratio",
        r"gross npas?(?: ratio)?|gross non[- ]performing assets?(?: ratio)?",
    ),
    "net_npa_pct": (
        "Net NPA ratio",
        r"net npas?(?: ratio)?|net non[- ]performing assets?(?: ratio)?",
    ),
    "provision_coverage_pct": ("Provision coverage ratio", r"provision coverage(?: ratio)?|pcr"),
    "net_interest_margin_pct": ("Net interest margin", r"net interest margins?|nim"),
    "capital_adequacy_pct": ("Capital adequacy ratio", r"capital adequacy(?: ratio)?|crar"),
    "cost_to_income_pct": ("Cost to income ratio", r"cost[- ]to[- ]income(?: ratio)?"),
}

#     The same as ready patterns. (?<![\w/]) and (?![\w/]) are word borders that also
#     work for a name with a slash, such as P/E.
ITEM_PATTERNS = {}
for item, (shown, names) in ITEM_NAMES.items():
    ITEM_PATTERNS[item] = re.compile(r"(?<![\w/])(?:" + names + r")(?![\w/])", re.IGNORECASE)


# 23. The end of a sentence inside a paragraph: a full stop after a small letter, a digit
#     or a bracket, then a space and a capital letter. "L.G. Balakrishnan" is not an end:
#     the letter in front of its full stops is a capital.
SENTENCE_BREAK = re.compile(r"(?<=[a-z0-9%\]\)])[.!?]\s+(?=[A-Z])")


def sentence_around(paragraph: str, position: int) -> str:
    start = 0
    end = len(paragraph)
    for match in SENTENCE_BREAK.finditer(paragraph):
        if match.end() <= position:
            start = match.end()
        elif match.start() >= position:
            end = match.start()
            break
    return paragraph[start:end]


# 23b. The sentence in front of the one at this position; "" for the first sentence
def sentence_before(paragraph: str, position: int) -> str:
    before_end = 0  # where the sentence in front ends
    for match in SENTENCE_BREAK.finditer(paragraph):
        if match.end() <= position:
            before_end = match.start()
    if before_end == 0:
        return ""
    return sentence_around(paragraph, before_end - 1)


# 24. Is this written number a year, such as 2026 or 2026-03-31?
#     A year alone is not a figure about an item: "in FY2026 [S8]" is not checked for names.
def is_year(written: str) -> bool:
    if DATE_PATTERN.fullmatch(written):
        return True
    return written.isdigit() and len(written) == 4 and 1900 <= int(written) <= 2100


# 25. Letters and digits only, small: "L.G." and "LG" are the same word
def plain(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", text.lower())


# 25b. The word a company is known by: the first word of its name that is not a
#      common word. "The Ramco Cements" gives "ramco", "Bank of Baroda" gives "baroda".
#      Without this, any sentence with the word "the" or "bank" would name such a company.
COMMON_NAME_WORDS = {"the", "bank", "of"}


def name_word(name: str) -> str:
    words = plain(name).split()
    for word in words:
        if word not in COMMON_NAME_WORDS:
            return word
    # every word is a common one: use the first, or nothing for an empty name
    return words[0] if words else ""


# 25c. Items whose names are everyday words ("growth", "high", "low", "trailing",
#      "traded at"). Such a word in a claim does not prove that the claim is about the item.
EVERYDAY_ITEMS = {"revenue_growth_pct", "week52_high", "week52_low", "trailing_pe", "share_price"}


# 25d. Does this text name an item by a name that is not an everyday word?
def names_an_item(text: str) -> bool:
    for item, pattern in ITEM_PATTERNS.items():
        if item not in EVERYDAY_ITEMS and pattern.search(text):
            return True
    return False


# 25e. The reasons a name is not accepted
def not_named(name: str) -> str:
    return f"this source is about {name}, but the sentence does not name it"


def not_named_at_the_end(name: str) -> str:
    return f"the cited Order line has {name} at that end, but the sentence does not name it"


# 26. The check: the sentence must name the item, and the peer or the median,
#     of every source it cites for a figure or a comparison
def check_names(text: str, sources: list[Source]) -> list[Problem]:
    by_tag = {}
    peer_names = set()
    for source in sources:
        by_tag[source.tag] = source
        if source.who and source.who != "median":
            peer_names.add(source.who)

    problems = []
    for index, paragraph in enumerate(split_paragraphs(text)):
        start = 0
        for group in TAG_GROUP.finditer(paragraph):
            claim_text = paragraph[start : group.start()]
            tags = TAG_NAME.findall(group.group())
            start = group.end()

            # 26a. Only a claim with a figure or a comparing word is checked.
            #      A tag after a company name or after a year alone says nothing wrong.
            has_figure = False
            for written in find_numbers(claim_text):
                if not is_year(written):
                    has_figure = True
            compare_words = find_compare_words(claim_text)
            if not has_figure and not compare_words:
                continue

            # 26b. The sentence the claim stands in, without its tags
            sentence = TAG_GROUP.sub(" ", sentence_around(paragraph, group.start()))
            sentence_words = plain(sentence).split()
            before = TAG_GROUP.sub(" ", sentence_before(paragraph, group.start()))

            #      A sentence that names no peer at all ("Its ROE was 12.30%") goes on
            #      about the company of the sentence in front, so that one counts too.
            names_someone = "median" in sentence_words
            for name in peer_names:
                if name_word(name) in sentence_words:
                    names_someone = True
            if not names_someone:
                sentence_words = plain(before).split() + sentence_words

            # 26c. Where the name of the item must stand. A claim that names an item
            #      itself must name the right one: in "Revenue was 396.10 crore [S9],
            #      EBITDA was 2,611.59 crore [S8]" both names are in the sentence, but
            #      each number stands under the wrong one. A claim that names no item
            #      ("... to 2,611.59 crore [S8]") may take the name from its sentence.
            #      Only the part of the claim inside this sentence counts.
            claim_part = sentence_around(claim_text, len(claim_text))
            #      A sentence that names no item at all ("It rose from A to B") goes on
            #      about the item of the sentence in front.
            item_place = sentence
            if names_an_item(claim_part):
                item_place = claim_part
            elif not names_an_item(sentence):
                item_place = before + " " + sentence

            for tag in tags:
                source = by_tag.get(tag)
                if source is None:
                    continue

                # 26d. The item: "Net income" for a line about net income
                if source.item in ITEM_PATTERNS:
                    if not ITEM_PATTERNS[source.item].search(item_place):
                        shown = ITEM_NAMES[source.item][0]
                        problems.append(Problem(index, f"[{tag}]", not_named(shown)))

                # 26e. The owner: a peer by the word it is known by, or the median
                if source.who:
                    word = name_word(source.who)
                    if word and word not in sentence_words:
                        owner = source.who
                        if owner == "median":
                            owner = "the peer median"
                        problems.append(Problem(index, f"[{tag}]", not_named(owner)))

                # 26f. "highest" and "lowest": when a peer stands at that end of the
                #      cited Order line, the sentence must name that peer.
                #      (The company of the report itself may be called "the company".)
                if source.text.startswith(ORDER_START):
                    entries = order_entries(source)
                    for written, kind in compare_words:
                        if kind not in (TOP, BOTTOM) or not entries:
                            continue
                        name, value = entries[0] if kind == TOP else entries[-1]
                        word = name_word(name)
                        if name in peer_names and word and word not in sentence_words:
                            problems.append(Problem(index, f"[{tag}]", not_named_at_the_end(name)))
    # 26f-2. and every number must stand with its owner (see check_owners below),
    #        and the two numbers of a comparison on their own sides (see check_sides)
    return problems + check_owners(text, sources) + check_sides(text, sources)


# ---------------------------------------------------------------------------
# Whose number is it? The name check above makes sure that a sentence names the peer
# of a line it cites. It did not see a number that is given to the wrong owner when
# both are named: "Its P/E of 24.70 [S150] is below the peer median of 19.76 [S150]"
# cites a line that holds both numbers, and names both owners, but each number stands
# with the wrong one. So for every number the cited line is asked whose it is.
# ---------------------------------------------------------------------------

# 26g. The owners of a number. The company of the report is OWN, the median is "median",
#      a peer is its name.
OWN = ""


#      The name of the company of the report: the first name of the company line
def company_name_of(sources) -> str:
    for source in sources:
        if source.names:
            return source.names[0]
    return ""


#      The two numbers of a Comparison line: (the company's, the other one).
#      "Comparison: P/E of X, 19.05, is below the peer median of 23.95" gives
#      (19.05, 23.95): the number of the company stands in front of "is below", the
#      number of the median or of the peer behind it. None when the line holds no such pair.
def comparison_sides(source: Source):
    if not source.text.startswith(COMPARISON_START):
        return None
    for words, kind in LINE_SAYS:
        if not words.startswith(" is ") or words not in source.text:
            continue
        left, right = source.text.split(words, 1)
        left_numbers = NUMBER_PATTERN.findall(left)
        right_numbers = NUMBER_PATTERN.findall(right)
        if left_numbers and right_numbers:
            return number_key(left_numbers[-1]), number_key(right_numbers[-1])
    return None


#      Whose number is this in one source line? An empty set means: the line does not say.
def owners_in_source(source: Source, key, company_name: str) -> set:
    # an Order line names every company in front of its number
    if source.text.startswith(ORDER_START):
        owners = set()
        for name, value in order_entries(source):
            if value == key:
                owners.add(OWN if name == company_name else name)
        return owners

    # a Comparison line: its first number is the company's, its second the median's
    # or the peer's
    if source.text.startswith(COMPARISON_START):
        owners = set()
        sides = comparison_sides(source)
        if sides is not None and sides[0] == key:
            owners.add(OWN)
        if sides is not None and sides[1] == key:
            owners.add(source.who)
        return owners

    # a line about one item of one company: all its numbers belong to that company
    if source.item and key in allowed_keys(source):
        return {source.who}
    return set()


# 26h. Whose number does the text say it is? The last owner named in front of the number
#      counts. "its" after the name of a peer can mean either company, so nothing is
#      said then. None means: the text does not say, or it is not clear.
WEAK_OWN_WORDS = {"its", "own", "their"}


def owner_said(words: list[str], peer_words: dict, own_word: str):
    said = None
    peer_seen = False
    for index, word in enumerate(words):
        if word == "median":
            said = {"median"}
            peer_seen = True
        elif word in peer_words and word == own_word:
            said = None  # a peer and the company are known by the same word
        elif word in peer_words:
            said = set(peer_words[word])
            peer_seen = True
        elif word == own_word:
            said = {OWN}
        elif word in ("company", "companys") and index > 0 and words[index - 1] == "the":
            said = {OWN}
        elif word in WEAK_OWN_WORDS:
            said = None if peer_seen else {OWN}
    return said


#      The words the owners are known by: the word of every peer -> the names of the
#      peers with that word, and the word of the company of the report
def owner_words(sources, company_name: str) -> tuple[dict, str]:
    peer_words = {}
    for source in sources:
        if source.who and source.who != "median":
            peer_words.setdefault(name_word(source.who), set()).add(source.who)
    return peer_words, name_word(company_name)


def shown_owner(owners: set) -> str:
    names = []
    for owner in sorted(owners):
        if owner == OWN:
            names.append("the company itself")
        elif owner == "median":
            names.append("the peer median")
        else:
            names.append(owner)
    return " or ".join(names)


# 26i. The check. The reason says how to put it right. A real report (Jamna Auto,
#      30 Dec 2026) had two summary drafts refused in a row: the reason only said what
#      was wrong. The drafts were not saved; real source lines tried later give the
#      same problems for "was below the peer median, at 19.05 [S111] versus 23.95 [S152]"
#      and for "19.05 [S111] for the company and 23.95 [S152] for the peer median".
#      Both are right, but the owner does not stand in front of its number.
OWNER_IN_FRONT = (
    "put each owner right in front of its own number: the number of the company first, "
    "then the words peer median or the name of the peer in front of the other number"
)


def check_owners(text: str, sources: list[Source]) -> list[Problem]:
    company_name = company_name_of(sources)
    if not company_name:
        return []  # without the company line nobody can say which numbers are its own

    by_tag = {source.tag: source for source in sources}
    peer_words, own_word = owner_words(sources, company_name)

    problems = []
    for index, paragraph in enumerate(split_paragraphs(text)):
        for claim_text, tags in split_claims(paragraph):
            cited = [by_tag[tag] for tag in tags if tag in by_tag]
            for position, written in numbers_in_order(claim_text):
                if is_year(written):
                    continue
                # whose number it is, according to the cited lines that hold it
                key = number_key(written)
                real = set()
                for source in cited:
                    real |= owners_in_source(source, key, company_name)
                if not real:
                    continue
                # whose number it is, according to the text in front of it
                said = owner_said(plain(claim_text[:position]).split(), peer_words, own_word)
                if said is None or said & real:
                    continue
                reason = (
                    f"the cited source gives this number for {shown_owner(real)}, "
                    f"but the sentence gives it to {shown_owner(said)}; " + OWNER_IN_FRONT
                )
                problems.append(Problem(index, written, reason))
    return problems


# ---------------------------------------------------------------------------
# The two sides of a comparison. The owner check reads the owner in front of a number.
# A sentence can leave an owner unsaid and still be wrong: "Compared with the peer
# median, P/E of 23.95 [S152] was below [S165] 19.05 [S111]" passed every check. Each
# number is in the line it cites, "below" is the direction of the Comparison line, and
# the owner check read "peer median" in front of 23.95 and nothing in front of 19.05.
# But the sentence gives the company the number of the median (found by trying the real
# source lines of Jamna Auto, 30 Dec 2026). So when a sentence leaves an owner unsaid,
# its numbers must stand in the order of the cited Comparison line: the company's first.
# ---------------------------------------------------------------------------

# 26i-2. The reason
SIDES_SWAPPED = (
    "the cited Comparison line gives the number of the company first and this number "
    "second, but the sentence gives this number first: write the number of the company "
    "first, then the comparing word, then this number with its owner in front of it"
)


# 26i-3. The check
def check_sides(text: str, sources: list[Source]) -> list[Problem]:
    by_tag = {source.tag: source for source in sources}
    peer_words, own_word = owner_words(sources, company_name_of(sources))

    problems = []
    for index, paragraph in enumerate(split_paragraphs(text)):
        for sentence in SENTENCE_BREAK.split(paragraph):
            # every number of the sentence in reading order, with the owner the text
            # names in front of it (None: the text does not say), and every cited tag
            numbers = []
            tags = []
            for claim_text, claim_tags in split_claims(sentence):
                tags += claim_tags
                for position, written in numbers_in_order(claim_text):
                    if is_year(written):
                        continue
                    said = owner_said(plain(claim_text[:position]).split(), peer_words, own_word)
                    numbers.append((number_key(written), written, said))

            judged = set()  # the two numbers of a line are judged once in a sentence
            for tag in tags:
                source = by_tag.get(tag)
                sides = comparison_sides(source) if source is not None else None
                if sides is None or sides in judged:
                    continue
                judged.add(sides)

                # where the sentence gives the number of the company and the other one
                # (two equal numbers both count as the company's: there is no order then)
                own_places = []
                other_places = []
                every_owner_said = True
                for place, (key, written, said) in enumerate(numbers):
                    if key not in sides:
                        continue
                    if key == sides[0]:
                        own_places.append(place)
                    else:
                        other_places.append(place)
                    if said is None:
                        every_owner_said = False
                if not own_places or not other_places:
                    continue
                # the text names an owner in front of each: the owner check has judged them
                if every_owner_said:
                    continue
                # refused only when every mention of the other number stands in front of
                # every mention of the number of the company
                if other_places[-1] < own_places[0]:
                    written = numbers[other_places[0]][1]
                    problems.append(Problem(index, written, SIDES_SWAPPED))
    return problems


# ---------------------------------------------------------------------------
# The year check: a number may only be given for the year its source line is about.
# Without it, "In FY2025 [S24], revenue was 2,611.59 crore [S8]" passes when S8 is the
# FY2026 line: the number and the year are both in a cited source, but not in the same one.
# ---------------------------------------------------------------------------

# 26j. The years a text speaks of: FY2026 and 2026-03-31 both give 2026
def years_in(text: str) -> set:
    years = set()
    for written in find_numbers(text):
        if is_year(written):
            years.add(int(written[:4]))
    return years


WRONG_YEAR = "the cited source gives this number for another year than the sentence names"

# 26k. The years that stand right behind a number: "2,611.59 crore in FY2026" gives 2026,
#      "growth of 15.04% from FY2025 to FY2026" gives both. An empty set means that no
#      year follows the number closely, in the same sentence.
YEAR_REACH = 30  # letters between the number and its year, or between two years


def years_behind(text: str, numbers: list[tuple[int, str]], place: int) -> set:
    years = set()
    end = numbers[place][0] + len(numbers[place][1])
    for position, written in numbers[place + 1 :]:
        between = text[end:position]
        if not is_year(written) or len(between) > YEAR_REACH or SENTENCE_BREAK.search(between):
            break
        years.add(int(written[:4]))
        end = position + len(written)
    return years


#      The years a source line gives a number for. A Change line holds two numbers with
#      a year behind each; a yearly line has its year in front, so all its years count.
def years_of_number(source: Source, key) -> set:
    numbers = numbers_in_order(source.text)
    years = set()
    for place, (position, written) in enumerate(numbers):
        if not is_year(written) and number_key(written) == key:
            years |= years_behind(source.text, numbers, place)
    return years or years_in(source.text)


# 26l. The check. The year right behind a number is its year ("2,611.59 crore in FY2025").
#      Before this, any year of the sentence was enough, so two years swapped inside one
#      sentence passed: "2,611.59 crore in FY2025 [S8] and 2,270.14 crore in FY2026 [S24]".
#      A number without a year behind it may still go with any year of its sentence
#      ("In FY2026, revenue was A and EBITDA was B"). A source line without a year
#      (market cap, peer median) can be cited with any year.
def check_years(text: str, sources: list[Source]) -> list[Problem]:
    by_tag = {}
    for source in sources:
        by_tag[source.tag] = source

    problems = []
    for index, paragraph in enumerate(split_paragraphs(text)):
        # the paragraph with its tags blanked out: every letter keeps its place
        bare = TAG_GROUP.sub(lambda tag: " " * len(tag.group()), paragraph)
        numbers = numbers_in_order(bare)

        start = 0
        for group in TAG_GROUP.finditer(paragraph):
            claim_start = start
            tags = TAG_NAME.findall(group.group())
            start = group.end()

            # the years named anywhere in the sentence of this claim
            sentence_years = years_in(TAG_GROUP.sub(" ", sentence_around(paragraph, group.start())))

            for place, (position, written) in enumerate(numbers):
                if position < claim_start or position >= group.start() or is_year(written):
                    continue
                # the years this number is given for
                named = years_behind(bare, numbers, place) or sentence_years
                if not named:
                    continue

                # the cited sources that hold this number, and whether one fits the years
                holders = 0
                fits = False
                for tag in tags:
                    source = by_tag.get(tag)
                    if source is None or number_key(written) not in allowed_keys(source):
                        continue
                    holders += 1
                    source_years = years_of_number(source, number_key(written))
                    if not source_years or source_years & named:
                        fits = True
                # a number that no cited source holds is a matter for check_text
                if holders and not fits:
                    problems.append(Problem(index, written, WRONG_YEAR))
    return problems


# ---------------------------------------------------------------------------
# The advice check: the report gives no opinion on buying or selling.
# The prompt says so; this makes sure of it in code.
# ---------------------------------------------------------------------------

# 27. Words of advice.
ADVICE_WORDS = re.compile(
    r"\b(?:undervalued|overvalued|upside|downside|recommend\w*|strong buy|"
    r"buy rating|sell rating|hold rating|should (?:buy|sell|hold)|accumulate|"
    r"attractive(?:ly)? valued|fair value)\b",
    re.IGNORECASE,
)
ADVICE = "this reads like investment advice; the report gives none"

#     "price target" is allowed only when the text says that something is NOT one:
#     "not a price target", "these are not price targets", "no price target".
#     The word that says no must stand shortly in front of it.
PRICE_TARGET = re.compile(r"\b(?:price targets?|target prices?)\b", re.IGNORECASE)
SAYS_NO = re.compile(r"\b(?:not|no|nor|never|neither|without|rather than)\b", re.IGNORECASE)
SAYS_NO_REACH = 30  # how many characters in front of "price target" are looked at


def check_advice(text: str) -> list[Problem]:
    problems = []
    for index, paragraph in enumerate(split_paragraphs(text)):
        # where each word of advice stands, so the problems come in reading order
        found = []
        for match in ADVICE_WORDS.finditer(paragraph):
            found.append((match.start(), match.group().lower()))
        for match in PRICE_TARGET.finditer(paragraph):
            before = paragraph[max(0, match.start() - SAYS_NO_REACH) : match.start()]
            if not SAYS_NO.search(before):
                found.append((match.start(), match.group().lower()))
        for position, written in sorted(found):
            problems.append(Problem(index, written, ADVICE))
    return problems


# ---------------------------------------------------------------------------
# The word check. The other checks look at digits and at comparing words. A sentence can
# be wrong without either: "net income doubled", "about three thousand crore",
# "margins are strong", "driven by demand", "expected to grow". The prompt forbids
# all of these; this makes sure of it in code.
# ---------------------------------------------------------------------------

# 28. Words that hide a calculation: a multiple or a share of another number,
#     or a judgement about a number that no source line makes ("most of", "debt-free").
#     "half-year", "first half" and "second half" are times, not shares: left alone.
#     "no debt figure" says that a number is missing, not that the debt is zero.
MATH_WORDS = re.compile(
    r"\b(?:doubl(?:e|ed|es|ing)|tripl(?:e|ed|es|ing)|trebl(?:e|ed|es|ing)|"
    r"quadrupl(?:e|ed|es|ing)|halv(?:e|ed|es|ing)|twice|thrice|"
    r"(?<!first )(?<!second )half(?![- ]year)|"
    r"(?:one|two)[- ]thirds?|a third of|(?:one|three)[- ]quarters? of|a quarter of|"
    r"one[- ]fifth|a fifth of|(?:two|three|four|five|ten|\d+)[- ]?fold|"
    r"most of|majority|bulk of|debt[- ]free|"
    r"(?:no|zero|nil) (?:debt|borrowings)(?! (?:figures?|numbers?|data|line|note)))\b",
    re.IGNORECASE,
)
HIDDEN_MATH = (
    "this word is a calculation of your own; give the numbers of the source lines "
    "instead, in digits and with their tags"
)

# 29. A number written in words. Only a number word in front of a unit counts:
#     "three thousand crore", "two percent", "several million".
#     "the two sets" or "over four years" is plain writing and is left alone.
NUMBER_WORD = (
    r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|"
    r"fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|"
    r"sixty|seventy|eighty|ninety|hundred|thousand|several|few|dozen)"
)
UNIT_WORD = (
    r"(?:hundred|thousand|lakhs?|crores?|million|billion|trillion|percent|per cent|"
    r"percentage points?|basis points?|times|days)"
)
WORD_NUMBERS = re.compile(
    r"\b" + NUMBER_WORD + r"(?:[\s-]+" + NUMBER_WORD + r")*[\s-]+" + UNIT_WORD + r"\b",
    re.IGNORECASE,
)
#     "thousands of crore", "millions of"
MANY_WORDS = re.compile(
    r"\b(?:hundreds|thousands|lakhs|crores|millions|billions|trillions) of\b", re.IGNORECASE
)
NUMBER_IN_WORDS = (
    "a number is written in words; write it in digits exactly as its source line does, "
    "with the tag of that line"
)

# 30. Words that judge the size of a number: "strong growth", "a sharp fall", "a large
#     part". A source line gives a number, never an opinion about it.
SIZE_WORDS = re.compile(
    r"\b(?:significant(?:ly)?|substantial(?:ly)?|considerabl[ey]|sharp(?:ly)?|steep(?:ly)?|"
    r"dramatic(?:ally)?|modest(?:ly)?|moderat\w*|slight(?:ly)?|marginal(?:ly)?|strong(?:ly)?|"
    r"weak(?:ly)?|healthy|robust|solid|poor(?:ly)?|impressive|massive|huge|tiny|minimal|"
    r"negligible|virtually|materially|notabl[ey]|comfortabl[ey]|cheap\w*|expensive|"
    r"good|bad|great|excellent|stellar|decent|superior|inferior|(?:un)?favou?rabl[ey]|"
    r"adequate(?:ly)?|ample|manageable|stretched|elevated|depressed|subdued|muted|"
    r"resilien\w*|exceptional(?:ly)?|remarkabl[ey]|rapid(?:ly)?|stead(?:y|ily)|"
    r"attractive(?:ly)?|dominant|dominat\w*|pricing power|"
    r"(?:well|far) (?:above|below)|much (?:higher|lower|more|less)|"
    r"(?:major|minor|main|sizeable) (?:part|share|portion|proportion|fraction)|"
    r"large|small|big)\b",
    re.IGNORECASE,
)
SIZE_JUDGED = (
    "this word judges the size of a number in your own words, and no source line says "
    "it; give the numbers and leave the word out"
)

#     Names of a class of companies that hold such a word: a "small finance bank" is a
#     kind of bank under Indian law, not a bank that somebody calls small. They are
#     covered with # signs like the names of companies (see hide_names), so the word
#     rules do not see them. The list is short on purpose: only the name of a class,
#     never words about a number ("a small part").
CLASS_NAMES = re.compile(
    r"\bsmall finance banks?\b"
    r"|\bsmall and medium(?:[- ]sized)? (?:enterprises|businesses)\b",
    re.IGNORECASE,
)


def hide_class_names(text: str) -> str:
    return CLASS_NAMES.sub(lambda match: "#" * len(match.group()), text)


# 31. Words that give a reason. The source lines hold numbers and a few notes; the
#     reason for a number is in none of them unless a note says it.
REASON_WORDS = re.compile(
    r"\b(?:due to|because of|because|therefore|hence|thus|consequently|attribut(?:es|ed|ing)|driven by|owing to|thanks to|as a result of|on the back of|"
    r"attributable to|led by|helped by|supported by|aided by|boosted by|hurt by|"
    r"weighed down by)\b",
    re.IGNORECASE,
)
REASON_GIVEN = (
    "this gives a reason that no source line gives; say what the numbers are, "
    "not why they are so"
)

# 32. Words that look into the future. The report has estimates calculated from past
#     numbers; it has no forecast and no expectation.
FUTURE_WORDS = re.compile(
    r"\b(?:(?:is|are|was|were) (?:expected|likely|set|poised|projected|forecast) to|"
    r"we expect|outlook|going forward|in the coming (?:years?|quarters?|months?)|"
    r"(?:should|will|would) (?:rise|grow|improve|fall|decline|recover|continue|increase|"
    r"decrease|reach|remain)|guidance|guided)\b",
    re.IGNORECASE,
)
FUTURE_SAID = (
    "this looks into the future; the report has estimates calculated from past numbers "
    "and nothing else about the future"
)

#     All word rules in one list: what to look for, and the reason given for it
WORD_RULES = [
    (MATH_WORDS, HIDDEN_MATH),
    (WORD_NUMBERS, NUMBER_IN_WORDS),
    (MANY_WORDS, NUMBER_IN_WORDS),
    (SIZE_WORDS, SIZE_JUDGED),
    (REASON_WORDS, REASON_GIVEN),
    (FUTURE_WORDS, FUTURE_SAID),
]


# 33. The plain words: the words that real reports used and a person has read, and the
#     small words of the language. The eval prints every word that is not in the file yet
#     (evals/run_report_eval.py).
KNOWN_WORDS_FILE = Path(__file__).parent / "report_known_words.txt"
KNOWN_WORDS = frozenset(KNOWN_WORDS_FILE.read_text(encoding="utf-8").split())

#     The words for the things a report speaks about. The source check uses them too.
FINANCIAL = (
    r"(?:margins?|profit\w*|earnings|income|revenues?|sales|turnover|debt|borrowings|"
    r"leverage|cash flows?|returns?|valuation|dividends?|costs?|expenses?|assets|"
    r"liabilit\w*|working capital|growth)"
)

#     The places where a text judges a number in its own words. A list of bad words is
#     never complete, so in these places it is the other way round: only a plain word,
#     a word of the cited source line, a name or a number may stand there.
#     a) after "is", "was", "looks", "remains":   "debt is tolerable", "this is a record"
#     b) after a word of change:                  "revenue rose nicely"
#     c) in front of a financial word, when the word ends like a describing word:
#                                                 "enviable margins", "handsome growth"
#     d) any word that ends in -ly:               "comfortably", "handsomely"
#     Only a word in small letters is looked at: a word with a capital is a name.
SMALL_WORD = r"([a-z][a-z'-]*)"
FILL_WORDS = (
    r"(?:\s+(?:not|also|only|both|still|then|again|now|each|all|very|quite|rather|fairly|"
    r"too|so|more|less|most|least|somewhat|relatively|a|an|the|its|their|no))*"
)
AFTER_LINKING = re.compile(
    r"\b(?:is|are|was|were|looks?|looked|remains?|remained|appears?|appeared|seems?|seemed|"
    r"stays?|stayed|becomes?|became)" + FILL_WORDS + r"\s+" + SMALL_WORD
)
AFTER_CHANGE = re.compile(
    r"\b(?:rose|risen|rises?|fell|fallen|falls?|grew|grown|grows?|"
    r"(?:increas|decreas|declin|improv|chang|mov)(?:ed|es|ing)|"
    r"(?:widen|narrow|expand|contract|climb|gain)(?:ed|s|ing)|"
    r"dropp(?:ed|ing)|drops?|slipp(?:ed|ing)|slips?)\s+" + SMALL_WORD
)
BEFORE_FINANCIAL = re.compile(r"\b" + SMALL_WORD + r"\s+" + FINANCIAL + r"\b")
DESCRIBING_END = re.compile(r"(?:ous|ive|able|ible|ful|less|ic|al|ant|ent|ish|ary|y|ed|ing|er|est)$")
ENDS_IN_LY = re.compile(r"\b([a-z]+ly)\b")
DESCRIBED = (
    "this word describes or judges in your own words: it is not in the source line the "
    "sentence cites; give the numbers and leave the word out"
)


#     Where such words stand in a paragraph: a list of (position, word)
def describing_words(paragraph: str) -> list[tuple]:
    # the tags are blanked out, so that "rose [S96] from" reads "rose from"
    bare = TAG_GROUP.sub(lambda tag: " " * len(tag.group()), paragraph)
    found = {}
    for pattern in (AFTER_LINKING, AFTER_CHANGE, ENDS_IN_LY):
        for match in pattern.finditer(bare):
            found[match.start(1)] = match.group(1)
    for match in BEFORE_FINANCIAL.finditer(bare):
        if DESCRIBING_END.search(match.group(1)):
            found[match.start(1)] = match.group(1)
    return sorted(found.items())


#     Is this a comparing word? The comparison check looks after those.
def is_compare_word(word: str) -> bool:
    for kind, pattern in COMPARE_PATTERNS:
        if pattern.fullmatch(word):
            return True
    return False


#     A plain word: every part of it ("peer-based" has two) is a known word, a word of
#     the cited lines, or a comparing word.
def is_plain(word: str, cited: str) -> bool:
    for part in word.replace("'s", "").split("-"):
        if len(part) < 2 or part in KNOWN_WORDS or is_compare_word(part):
            continue
        # a word of the cited lines, also in its plural: "manufacturer", "manufacturers"
        if re.search(r"\b" + re.escape(part) + r"s?\b", cited):
            continue
        return False
    return True


# 34. The check. Two things are not refused:
#     - a word inside a known name ("Solid Stone Limited"),
#     - a word that the source line cited in the same sentence uses itself. A note of
#       ours may say "not meaningful for a bank", and "ROCE before exceptional items" is
#       the name of an item: the LLM may repeat what the line says. It may not borrow
#       the word for another sentence: "the valuation is high" does not become true
#       because another line is called "52 week high".
#     A source line can give a reason itself. Our notes do it with "so": "The statements
#     are in another currency than the share price, so there is no grid." A sentence
#     that cites such a line may say the same with "because".
REASON_IN_SOURCE = re.compile(r"\b(?:so|because|therefore|which is why)\b", re.IGNORECASE)
REASON_LINKS = ("because", "therefore", "hence", "thus", "consequently", "attributes", "attributed", "attributing")


#     The source lines a sentence cites
def cited_sources(sentence: str, sources) -> list:
    cited = set(re.findall(r"S\d+", " ".join(match.group() for match in TAG_GROUP.finditer(sentence))))
    return [source for source in sources if source.tag in cited]


def cites_a_reason(sentence: str, sources) -> bool:
    for source in cited_sources(sentence, sources):
        # copied text can say "because" about anything: it gives no leave
        if source.untrusted:
            continue
        if REASON_IN_SOURCE.search(source.text):
            return True
    return False


#     What the cited lines of a sentence say, in small letters and with the names
#     covered: a word of a company name is not something a line "says".
#     Text copied from a document or a web page does not count: a judging word
#     ("strong"), a reason or a forecast is not allowed because the company's own
#     report uses it.
def cited_text(sentence: str, sources, with_names: bool = False) -> str:
    lines = " ".join(
        source.text
        for source in cited_sources(sentence, sources)
        if not source.untrusted
    )
    if with_names:
        return lines.lower()
    return hide_names(lines, sources).lower()


#     describing: also look at the places where a text judges (34b). A section that is
#     written from copied text switches it off: there check_grounded looks at every
#     word of every sentence, not only at these places.
def check_words(text: str, sources=(), describing: bool = True) -> list[Problem]:
    problems = []
    for index, paragraph in enumerate(split_paragraphs(text)):
        hidden = hide_class_names(hide_names(paragraph, sources))
        # where each word stands, so the problems come in reading order
        found = []
        allowed = []  # the places of the words a list knows and the cited line says

        # 34a. the words on the lists
        for pattern, reason in WORD_RULES:
            for match in pattern.finditer(hidden):
                written = match.group().lower()
                sentence = sentence_around(paragraph, match.start())
                if re.search(r"\b" + re.escape(written) + r"\b", cited_text(sentence, sources)):
                    allowed.append((match.start(), match.end()))
                    continue
                # "because" or "therefore" in a sentence that cites a line which gives the reason
                if written in REASON_LINKS and cites_a_reason(sentence, sources):
                    allowed.append((match.start(), match.end()))
                    continue
                found.append((match.start(), match.end(), written, reason))

        # 34b. a word that is on no list, in a place where a judgement is made
        #      A word that 34a refused or let through is not looked at again.
        listed = allowed + [(start, end) for start, end, written, reason in found]
        for position, written in describing_words(hidden) if describing else []:
            if any(start <= position < end for start, end in listed):
                continue
            sentence = sentence_around(paragraph, position)
            # here the names count too: for the industry "Drug Manufacturers" a text
            # may say "is a drug manufacturer"
            if is_plain(written, cited_text(sentence, sources, with_names=True)):
                continue
            found.append((position, position + len(written), written, DESCRIBED))

        for start, end, written, reason in sorted(found):
            problems.append(Problem(index, written, reason))
    return problems


# ---------------------------------------------------------------------------
# The source check. A word list can never be complete. This check does not look for
# words: a sentence that speaks about a financial item must cite a source line at all.
# "Margins have been under pressure." names an item and cites nothing, so it is refused
# whatever words it uses. With a tag, the name check then makes sure that the cited
# line is about that item.
# ---------------------------------------------------------------------------

# 35. What counts as "speaks about a financial item": the items of the source lines
#     (see ITEM_NAMES), and the everyday words for the same things. "Margins", "profit"
#     and "debt" are not the full name of an item, but a sentence with them is about one.
FINANCIAL_WORDS = re.compile(r"\b" + FINANCIAL + r"\b", re.IGNORECASE)


def speaks_about_financials(sentence: str) -> bool:
    return names_an_item(sentence) or bool(FINANCIAL_WORDS.search(sentence))


#     The reason, and how a sentence is shown in a problem: its first words
UNSOURCED = (
    "this sentence speaks about a financial item but cites no source line; end it with "
    "the tag of the line it is based on, or leave it out"
)
SHOWN_WORDS = 6


def first_words(sentence: str) -> str:
    words = sentence.split()
    shown = " ".join(words[:SHOWN_WORDS])
    if len(words) > SHOWN_WORDS:
        shown += " ..."
    return f'"{shown}"'


# 36. The check
def check_sourced(text: str, sources=()) -> list[Problem]:
    problems = []
    for index, paragraph in enumerate(split_paragraphs(text)):
        # names are covered first: "Apple Inc. Its ..." must not end a sentence early,
        # and a company called "Revenue Group" must not count as the item revenue
        hidden = hide_names(paragraph, sources)

        # 35a. Where every sentence starts and ends (the same places in both texts)
        spans = []
        start = 0
        for match in SENTENCE_BREAK.finditer(hidden):
            spans.append((start, match.start() + 1))
            start = match.end()
        spans.append((start, len(hidden)))

        # 35b. A sentence with a tag is a matter for the other checks
        for start, end in spans:
            sentence = hidden[start:end]
            if TAG_GROUP.search(sentence):
                continue
            if speaks_about_financials(sentence):
                problems.append(Problem(index, first_words(paragraph[start:end]), UNSOURCED))
    return problems


# ---------------------------------------------------------------------------
# The grounded check, for a section that is written from pieces of text copied out of
# a document (the business overview). The LLM knows many companies from its training:
# it could add things that are true, half true or made up, and no number check would
# see it. So the rule for numbers is used for words too: every word of a sentence must
# stand in the source the sentence cites. Only the small words of the language
# ("the", "is", "makes") are free.
# The check cannot tell whether a sentence means what its source means. It makes sure
# that no name, product, place or activity comes from anywhere else than the source.
# ---------------------------------------------------------------------------

# 37. The small words: free in every sentence. They are in report_small_words.txt.
SMALL_WORDS_FILE = Path(__file__).parent / "report_small_words.txt"
SMALL_WORDS = frozenset(SMALL_WORDS_FILE.read_text(encoding="utf-8").split())

#     One word: letters, and ' inside it ("company's")
WORD_PATTERN = re.compile(r"[A-Za-z][A-Za-z']*")


#     The words of a text, in small letters and without 's.
#     The curly apostrophe of a PDF is read as a straight one ("Company\u2019s").
def words_of(text: str) -> list[str]:
    words = []
    for word in WORD_PATTERN.findall(text.replace("\u2019", "'").lower()):
        words.append(word.replace("'s", "").strip("'"))
    return words


# 38. Is a written word the same as a printed one? The two may be two forms of one
#     word: "spring" and "springs", "company" and "companies", "manufactures" and
#     "manufacturing". Words that only start alike are not the same: "plant" and
#     "planet", "part" and "partner", "bank" and "bankrupt".
#     So each word is taken back to the words it can be a form of, and the two must
#     share one of them. Two real reports showed that the LLM copies nearly every word
#     as it is printed, so only the plain forms are let through: the plural and the
#     forms of a verb. "India" and "Indian" are two words here.
MIN_BASE_LETTERS = 3  # a shared word must have at least this many letters


#     The words a word can be a form of, and the word itself
def base_forms(word: str) -> set[str]:
    forms = {word}
    # companies -> company, supplied -> supply
    if word.endswith("ies") or word.endswith("ied"):
        forms.add(word[:-3] + "y")
    # springs -> spring, makes -> make
    if word.endswith("s"):
        forms.add(word[:-1])
    # buses -> bus, boxes -> box, bushes -> bush
    if word.endswith(("ses", "xes", "zes", "ches", "shes")):
        forms.add(word[:-2])
    # formed -> form, traded -> trade
    if word.endswith("ed"):
        forms.add(word[:-2])
        forms.add(word[:-1])
    # forming -> form, trading -> trade. Not "thing" -> "the": what is left in front
    # of "ing" must be long enough itself.
    if word.endswith("ing") and len(word) - 3 >= MIN_BASE_LETTERS:
        forms.add(word[:-3])
        forms.add(word[:-3] + "e")
    # a word of one or two letters is the form of nothing: "UK" must be printed as "UK"
    return {form for form in forms if len(form) >= MIN_BASE_LETTERS}


def same_word(written: str, printed: str) -> bool:
    if written == printed:
        return True
    return bool(base_forms(written) & base_forms(printed))


# 39. The reasons
NO_SOURCE_TAG = (
    "this sentence cites no source; end it with the tag of the source it is based on, "
    "or leave it out"
)
NOT_IN_SOURCE = (
    "this word is not in the source the sentence cites; use the words of that source, "
    "or leave the sentence out"
)


#     A refused word often stands in the source in another form: "distributes" where
#     the page prints "distribution". A real overview lost its main paragraph this way:
#     the rewrite did not know which word to use (Jamna Auto, 30 Dec 2026). So the
#     reason names the printed word. The word stays refused: this is help for the
#     rewrite, not leave.
NEAR_LETTERS = 5        # the two words start with this many same letters
MAX_SHOWN_LETTERS = 30  # a longer printed word is not shown


#     The printed word that starts most like the refused word, or "" when none does
def printed_like(word: str, printed) -> str:
    best = ""
    best_same = 0
    # sorted: the same answer every time, also when two words are equally near
    for other in sorted(printed):
        if len(other) > MAX_SHOWN_LETTERS:
            continue
        same = 0
        for one, two in zip(word, other):
            if one != two:
                break
            same += 1
        if same >= NEAR_LETTERS and same > best_same:
            best = other
            best_same = same
    return best


#     The reason for one refused word
def not_in_source(word: str, printed) -> str:
    like = printed_like(word, printed)
    if not like:
        return NOT_IN_SOURCE
    return (
        f'this word is not in the source the sentence cites; the source prints "{like}": '
        "write that word as it is printed, or leave the sentence out"
    )


#     A short form in front of a full stop: "Pvt.", "Ltd.", "Inc.", "M/s.". Copied text
#     holds the names of customers and suppliers, which our code does not know (the
#     name of the company itself is covered by hide_names). The full stop of a short
#     form stands inside such a name and ends no sentence. When a sentence really ends
#     with one and has no tag, it is read together with the next sentence, so its words
#     must stand in the source that sentence cites: nothing gets through unchecked.
#     "i.e.", "e.g." and "w.e.f." (with effect from) stand in the middle of a sentence
#     too. A real overview copied "two markets i.e. India and Outside India" from its
#     page and was refused for a sentence without a tag (Jamna Auto, 30 Dec 2026).
SHORT_FORM = re.compile(
    r"(?:\b(?:ltd|pvt|inc|co|corp|llc|llp|plc|bros|mr|mrs|ms|dr|no|nos|vs|etc|viz"
    r"|i\.e|e\.g|w\.e\.f)|m/s)$",
    re.IGNORECASE,
)


#     The sentences of one paragraph of copied-text writing. Names are covered first,
#     so that "Sample Inc. Its ..." does not end a sentence early (the same places in
#     both texts, see check_sourced). A sentence without a word is left out.
def quoted_sentences(paragraph: str, sources) -> list[str]:
    hidden = hide_names(paragraph, sources)
    spans = []
    start = 0
    for match in SENTENCE_BREAK.finditer(hidden):
        # "Sample Trucks Pvt. Ltd.": the full stop of a short form ends no sentence
        if SHORT_FORM.search(hidden[:match.start()]):
            continue
        spans.append((start, match.start() + 1))
        start = match.end()
    spans.append((start, len(hidden)))

    sentences = []
    for start, end in spans:
        sentence = paragraph[start:end]
        if words_of(TAG_GROUP.sub(" ", sentence)):
            sentences.append(sentence)
    return sentences


# 40. The check
#     compare_free: a comparing word ("rose", "higher") is not looked at here, because
#     the comparison check looks after it. A section written from web pages has no line
#     of our own that can back a comparison, so there a comparing word is a word like
#     any other: the cited source must print it (compare_free=False).
#     names_free: the words of a known name are free in every sentence: "Sample",
#     "Works" and "Limited". That is right for text about the company itself. A web
#     page is about an industry, a country or the world: there a name must stand in
#     the cited source like every other word (names_free=False), or the name of the
#     company could be written into a sentence that is not about it.
def check_grounded(
    text: str, sources=(), compare_free: bool = True, names_free: bool = True
) -> list[Problem]:
    name_words = set()
    for name in known_names(sources) if names_free else []:
        name_words.update(words_of(name))

    problems = []
    for index, paragraph in enumerate(split_paragraphs(text)):
        for sentence in quoted_sentences(paragraph, sources):
            # 40b. Every sentence must cite a source we gave
            cited = cited_sources(sentence, sources)
            if not cited:
                problems.append(Problem(index, first_words(sentence), NO_SOURCE_TAG))
                continue

            # 40c. The words the cited sources print
            printed = set()
            for source in cited:
                printed.update(words_of(source.text))

            # 40d. Every word of the sentence: a small word, a word of a known name,
            #      a comparing word (check_comparisons looks after those), or a word
            #      of the cited sources. A word is reported once per sentence.
            refused = []
            for word in words_of(TAG_GROUP.sub(" ", sentence)):
                if len(word) < 2 or word in SMALL_WORDS or word in name_words:
                    continue
                if compare_free and is_compare_word(word):
                    continue
                if any(same_word(word, other) for other in printed):
                    continue
                if word not in refused:
                    refused.append(word)
            for word in refused:
                problems.append(Problem(index, word, not_in_source(word, printed)))
    return problems


# ---------------------------------------------------------------------------
# A "not" must not get lost, and must not be added.
# The grounded check compares words. "The company has manufacturing plants [S2]" would
# pass when the source says "We do not have any manufacturing plants": every word of it
# stands in the source. So this check looks at what stands behind a "not" (or "no",
# "never", "without"):
# - what the source says with "not", the text may not say without one;
# - what the text says with "not", the source must say with "not" too.
# It is a rule about words that stand next to each other, not about meaning: it takes
# the first words behind the "not", up to the end of its clause.
# ---------------------------------------------------------------------------

# 41. The words that turn a statement round
NEGATION_WORDS = frozenset(
    {"not", "no", "never", "without", "neither", "nor", "none", "cannot", "nil"}
)
#     "S. No. 1", "Sr No 1" and "No. of plants" count things: this "No" is a number
NUMBER_SIGNS = frozenset({"s", "sr", "sl"})
#     This many words behind a "not" say what is turned round
NEGATED_WORDS = 2
#     One word ("B2B" is one too), or one sign that ends a clause
CLAUSE_PART = re.compile(r"[A-Za-z][A-Za-z0-9']*|[.,;:!?()/]")
CLAUSE_ENDS = frozenset({".", ",", ";", ":", "!", "?", "(", ")", "/", "but", "however"})

NOT_LOST = (
    'the source says this with "not" (or "no", "without"); say it with that word too, '
    "or leave the sentence out"
)
NOT_ADDED = (
    'the source does not say this with "not" (or "no", "without"); say it as the '
    "source does, or leave the sentence out"
)


def is_negation(word: str) -> bool:
    return word in NEGATION_WORDS or word.endswith("n't")


#     The words and clause signs of a text: small letters, without 's.
#     The curly apostrophe of a PDF is read as a straight one ("doesn\u2019t").
def clause_parts(text: str) -> list[str]:
    parts = []
    for part in CLAUSE_PART.findall(text.replace("\u2019", "'").lower()):
        parts.append(part.replace("'s", "").strip("'") or part)
    return parts


#     For every "not" of a text: the first words that follow it in its clause, at most
#     NEGATED_WORDS of them. Small words are skipped: in "do not have any plants" the
#     word that is turned round is "plants". A "not" with nothing behind it gives an
#     empty list.
def negated_words(text: str) -> list[list[str]]:
    parts = clause_parts(text)
    groups = []
    for position, part in enumerate(parts):
        if not is_negation(part):
            continue
        # a "No" that counts things
        if part == "no":
            before = parts[position - 1] if position > 0 else ""
            after = parts[position + 1] if position + 1 < len(parts) else ""
            if before in NUMBER_SIGNS or after in (".", "of"):
                continue
        group = []
        for later in parts[position + 1:]:
            if later in CLAUSE_ENDS or len(group) == NEGATED_WORDS:
                break
            if len(later) < 2 or later in SMALL_WORDS or is_negation(later):
                continue
            group.append(later)
        groups.append(group)
    return groups


#     Does every word of the first list stand in the second, in one of its forms?
def holds_all(words: list[str], others: list[str]) -> bool:
    for word in words:
        if not any(same_word(word, other) for other in others):
            return False
    return True


# 42. The check
def check_negations(text: str, sources=()) -> list[Problem]:
    problems = []
    for index, paragraph in enumerate(split_paragraphs(text)):
        for sentence in quoted_sentences(paragraph, sources):
            cited = cited_sources(sentence, sources)
            if not cited:
                # check_grounded reports a sentence without a source
                continue
            written = TAG_GROUP.sub(" ", sentence)
            written_parts = clause_parts(written)
            in_source = negated_words(" ".join(source.text for source in cited))
            found = []

            # 42a. Lost: the source says it with "not", the sentence says it without
            if not any(is_negation(part) for part in written_parts):
                for group in in_source:
                    if group and holds_all(group, written_parts):
                        found.append((" ".join(group), NOT_LOST))

            # 42b. Added: the sentence says it with "not", the source does not.
            #      The words behind the "not" of the sentence must stand right behind
            #      a "not" of the source. A "not" with nothing behind it cannot be
            #      looked up, so it is refused too.
            for group in negated_words(written):
                said = False
                for behind in in_source:
                    if group and holds_all(group, behind):
                        said = True
                if not said:
                    found.append((" ".join(["not"] + group), NOT_ADDED))

            # one problem for one thing, also when the source says it twice
            for words, reason in dict.fromkeys(found):
                problems.append(Problem(index, words, reason))
    return problems


# ---------------------------------------------------------------------------
# The report speaks ABOUT the company, not AS the company.
# An annual report says "we" and "our". Copied into a report, "Our operations are spread
# across 290 locations" reads as if the writer of the report had them. A real overview
# was written this way (Infosys, 29 Dec 2026): the word check lets these words pass,
# because they are small words and the piece says them too.
# ---------------------------------------------------------------------------

# 43. The words of somebody who speaks about himself. "us" counts in small letters
#     only: "US" is a country.
FIRST_PERSON = re.compile(r"\b(?:[Ww]e|[Oo]ur|[Oo]urs|[Oo]urselves|us)\b")
NOT_AS_THE_COMPANY = (
    'the report speaks about the company, not as the company; write "the Company" or '
    '"it" for "we", and "its" for "our", also when the source says "we"'
)


# 44. The check. Names are covered first: a company may be called "We Care Limited".
def check_first_person(text: str, sources=()) -> list[Problem]:
    problems = []
    for index, paragraph in enumerate(split_paragraphs(text)):
        words = []
        for match in FIRST_PERSON.finditer(hide_names(paragraph, sources)):
            word = match.group().lower()
            # a word is reported once per paragraph
            if word not in words:
                words.append(word)
        for word in words:
            problems.append(Problem(index, word, NOT_AS_THE_COMPANY))
    return problems


# ---------------------------------------------------------------------------
# A section that is written from web pages (the industry section).
# Every source of it is ONE sentence of a web page: untrusted text. The grounded check
# (40) makes sure that every word of a written sentence stands in the printed sentence
# it cites. The checks below look at what the grounded check cannot see.
# ---------------------------------------------------------------------------

# 45. Words that look into the future: the wide list.
#     FUTURE_WORDS (32) is written for our own number lines. A web page looks into the
#     future in many more words: "poised", "aims", "target", "by 2030". The list is
#     used twice: a printed sentence with one of these words is never shown to the LLM
#     (see report_industry_service), and a written sentence with one is refused.
#     "may" counts in small letters only: "May" is a month. "(E)" marks an estimate
#     for a year that has not ended.
FORECAST_WORDS = re.compile(
    r"\b(?:will|would|shall|could|might|should|(?-i:may)|"
    r"expect\w*|project(?:ed|ion|ions|ing)|forecast\w*|anticipat\w*|predict\w*|"
    r"poised|slated|set to|likely|unlikely|aim(?:s|ed|ing)?|plan(?:s|ned|ning)?|"
    r"target(?:s|ed|ing)?|outlook|upcoming|going forward|prospects?|potential|"
    r"(?:next|coming) (?:years?|decade|fiscal|quarters?)|"
    r"by (?:FY\s?'?\d{2,4}|20\d{2}))\b"
    r"|\(E\)",
    re.IGNORECASE,
)
FORECAST_SAID = (
    "this looks into the future; this section repeats what the pages report about the "
    "past and the present, so leave it out, also when the source says it"
)


def check_forecast(text: str, sources=()) -> list[Problem]:
    problems = []
    for index, paragraph in enumerate(split_paragraphs(text)):
        words = []
        # names are covered first: a company may be called "Target Corporation"
        for match in FORECAST_WORDS.finditer(hide_names(paragraph, sources)):
            word = match.group().lower()
            # a word is reported once per paragraph
            if word not in words:
                words.append(word)
        for word in words:
            problems.append(Problem(index, word, FORECAST_SAID))
    return problems


# 46. Words that rank or praise: "the largest", "leading", "world-class". A page can
#     say them; the report cannot check them, and they are an opinion, not a fact.
#     The words for the top and the bottom come from the list of comparing words (15).
RANK_WORDS = re.compile(
    r"\b(?:"
    + "|".join(words for kind, words in COMPARE_WORDS if kind in (TOP, BOTTOM))
    + r"|fastest|foremost|premier|world[- ]class|renowned|prominent|top|boasts?)\b",
    re.IGNORECASE,
)
RANKED = (
    "this ranks or praises; a page can say it, but it is an opinion and this report "
    "cannot check it, so leave the word out, also when the source uses it"
)


def check_ranks(text: str, sources=()) -> list[Problem]:
    problems = []
    for index, paragraph in enumerate(split_paragraphs(text)):
        words = []
        for match in RANK_WORDS.finditer(hide_names(paragraph, sources)):
            word = match.group().lower()
            if word not in words:
                words.append(word)
        for word in words:
            problems.append(Problem(index, word, RANKED))
    return problems


# 47. One written sentence repeats ONE printed sentence. With two sources behind one
#     sentence, the subject of one page could be joined to the number of another.
ONE_SOURCE = (
    "this sentence cites more than one source; a sentence of this section repeats one "
    "sentence of one page, so cite one source and say what another source says in a "
    "sentence of its own"
)


def check_one_source(text: str, sources=()) -> list[Problem]:
    problems = []
    for index, paragraph in enumerate(split_paragraphs(text)):
        for sentence in quoted_sentences(paragraph, sources):
            if len(cited_sources(sentence, sources)) > 1:
                problems.append(Problem(index, first_words(sentence), ONE_SOURCE))
    return problems


# 47b. Where the tag of a copied sentence stands. The rules ask for "... in 2025 [S41]."
#      Two real first drafts (30 Dec 2026) put the tag behind the full stop that the
#      source ends with ("... annually. [S260] The domestic ..."), and one rewrite left
#      the full stops out ("... annually [S260]"). All of them were right copies. The
#      first form was refused, because two sentences read as one; the second was shown
#      without a full stop. So the punctuation is put in order before the checks:
#      - a tag behind a full stop moves in front of it,
#      - a paragraph that ends with a tag gets its full stop.
#      No word and no tag is changed.
TAG_AFTER_STOP = re.compile(
    r"([.!?])[ \t]*(" + TAG_GROUP.pattern + r")(?=[ \t]+[A-Z]|[ \t\r]*$)", re.MULTILINE
)
TAG_AT_THE_END = re.compile(r"(" + TAG_GROUP.pattern + r")(?=[ \t\r]*$)", re.MULTILINE)


def tags_in_place(text: str) -> str:
    def moved(match) -> str:
        stop, tags = match.group(1), match.group(2)
        # "... made by Sample Inc. [S3] The ...": the full stop of a short form stays
        if SHORT_FORM.search(text[:match.start()]):
            return stop + " " + tags + "."
        return " " + tags + stop

    text = TAG_AFTER_STOP.sub(moved, text)
    return TAG_AT_THE_END.sub(lambda match: match.group(1) + ".", text)


# ---------------------------------------------------------------------------
# A sentence of a web section is COPIED from the sentence it cites.
# The grounded check (40) looks at words one by one. A page prints: "The domestic auto
# component industry was valued at about $80.2 billion in 2025, a small fraction of
# the global market, which exceeds $2.1 trillion." Every word and every number of
# "The global market was valued at about $80.2 billion" stands in that sentence, and
# the sentence is wrong. No rule about single words can see that.
# So a sentence written from a web page is not put into other words at all. It is the
# source from its first word on, in the same order, with nothing added, changed or
# left out. The source may be shortened at its end only, and only where a clause ends:
# - the copy starts with the first word of the source. A copy that starts later has
#   lost its subject ("accounting for 17% of the market": who?), and a reader gives it
#   the subject of the sentence in front of it,
# - the copy ends where the source ends, or right in front of a comma, a semicolon, a
#   colon, a dash or an opening bracket of the source. A cut in the middle of a clause
#   can turn a statement round: "employs 5 million people fewer than in 2020",
# - it does not end right in front of a year: "... $700 billion, in 2022" keeps
#   its year,
# - and it does not end in the middle of a list of counted things: "12 public banks,
#   21 private banks, 44 foreign banks and 11 small banks" is copied to its end.
# The check cannot tell whether every shortened sentence still means what the page
# means (a list of things without numbers can still be cut after its first item). It
# makes sure that no subject is joined to the number of another one.
# ---------------------------------------------------------------------------

# 48. The words every sentence of a web page starts with as a source (written by
#     report_material_service). They are ours, not the page's: no copy starts in them.
WEB_START = "Web page text: "

#     The parts of a text for this check: a range of numbers ("15-17"), a number, a
#     word, or the % sign. A range is one part: "15" alone is not what the page says.
RANGE_PATTERN = r"\d[\d,]*(?:\.\d+)?\s?[-\u2013]\s?\d[\d,]*(?:\.\d+)?"
COPY_PART = re.compile(
    RANGE_PATTERN + "|" + NUMBER_PATTERN.pattern + r"|[A-Za-z][A-Za-z']*|%"
)
#     A copy is at least this many parts long: two or three words are not a statement
MIN_COPIED_PARTS = 5
#     The signs in front of which a clause ends. A hyphen and a short dash count only
#     with a space in front of them: "year-on-year" and "15-17" are one word each.
CLAUSE_SIGNS = ",;:(\u2014"
SPACED_DASHES = (" -", " \u2013")


#     The parts of a text, in reading order: (value, written, position).
#     Two parts are the same when their values are: a word in small letters and
#     without 's, a number by its value ("246.40" and "246.4"), a range without spaces.
def copy_parts(text: str) -> list[tuple]:
    parts = []
    for match in COPY_PART.finditer(text.replace("\u2019", "'")):
        written = match.group()
        if written == "%":
            value = "%"
        elif written[0].isdigit() and NUMBER_PATTERN.fullmatch(written):
            value = number_key(written)
        elif written[0].isdigit():
            value = written.replace(" ", "").replace("\u2013", "-")
        else:
            value = written.lower().replace("'s", "").strip("'")
            if not value:
                continue
        parts.append((value, written, match.start()))
    return parts


#     How many parts of "written" stand at the start of "printed", one after the other
def copied_from_start(written: list, printed: list) -> int:
    count = 0
    while count < len(written) and count < len(printed):
        if written[count][0] != printed[count][0]:
            break
        count += 1
    return count


#     Does a clause of the source end right behind its first "count" parts? It does
#     where the source ends, and in front of a comma, a semicolon, a colon, a dash or
#     an opening bracket: the signs between this part and the next one say it.
def ends_a_clause(text: str, printed: list, count: int) -> bool:
    if count >= len(printed):
        return True
    last = printed[count - 1]
    between = text[last[2] + len(last[1]):printed[count][2]]
    if any(sign in between for sign in CLAUSE_SIGNS):
        return True
    return any(dash in between for dash in SPACED_DASHES)


# 49. The reasons
HOW_TO_COPY = (
    "copy that source from its first word on, exactly as it prints its words and in "
    "the same order, with nothing added, changed or left out; you may only stop "
    "early, right in front of a comma of the source"
)
TOO_SHORT_A_COPY = "this sentence is too short to say what its source says; " + HOW_TO_COPY
STOPS_MID_CLAUSE = (
    "the copy stops in the middle of a clause of the source; stop where the source "
    "ends, or right in front of one of its commas"
)
YEAR_CUT_OFF = (
    "the source names a year right behind these words; copy it too, so that the "
    "sentence says which year it is about"
)
LIST_CUT_OFF = (
    "the copy stops in the middle of a list of the source; copy the list to its end, "
    "up to a later comma or the end of the source, or do not use that source"
)
#     A year within this many parts behind the end of a copy belongs to the copy
YEAR_REACH_PARTS = 3
#     Numbers written as words, and the words that join the last item of a list
COUNT_WORDS = frozenset(
    {"two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"}
)
LIST_JOINERS = ("and", "or")


#     Does the source name a year right behind this place? "2025" is a year, and so
#     is the number behind "FY" ("FY26").
def year_follows(printed: list, place: int) -> bool:
    for spot in range(place, min(place + YEAR_REACH_PARTS, len(printed))):
        written = printed[spot][1]
        if not written[0].isdigit():
            continue
        if is_year(written) or (spot > 0 and printed[spot - 1][0] == "fy"):
            return True
    return False


#     Does a list of the source go on right behind this place? Two signs say so:
#     - a comma with a number right behind it: "12 public banks, 21 private banks, 44
#       foreign banks" goes on with ", 11 small banks". "and" or "or" in front of the
#       number changes nothing, and a number written as a word counts too ("five").
#     - a bracket with "and" or "or" right behind it: "11 small banks (SBs) and five
#       payment banks". The bracket is an aside in the middle of the list.
#     A real draft about banks stopped behind "44 foreign banks": it read as the whole
#     list, and two kinds of banks were lost (State Bank of India, 31 Dec 2026).
def list_goes_on(text: str, printed: list, count: int) -> bool:
    if count >= len(printed):
        return False
    last = printed[count - 1]
    place = last[2] + len(last[1])
    between = text[place:printed[count][2]]

    # a bracket: look at the first part behind its closing sign
    if "(" in between:
        closing = text.find(")", place)
        behind = [part for part in printed[count:] if part[2] > closing]
        return closing != -1 and bool(behind) and behind[0][0] in LIST_JOINERS

    # a comma: look at the part behind it, or behind its "and" or "or"
    if "," not in between:
        return False
    following = printed[count]
    if following[0] in LIST_JOINERS and count + 1 < len(printed):
        following = printed[count + 1]
    return following[1][0].isdigit() or following[0] in COUNT_WORDS


#     The reason for a sentence that is not a copy: where it leaves the source.
#     count: how many of its parts stand at the start of the source.
def not_copied(written: list, printed: list, count: int) -> str:
    if count == 0:
        start = " ".join(part[1] for part in printed[:3])
        return (
            "this sentence is not copied from the source it cites: the source starts "
            f'with "{start}"; ' + HOW_TO_COPY
        )
    copied = " ".join(part[1] for part in written[max(0, count - 3):count])
    if count >= len(printed):
        return (
            f'this sentence is not copied from the source it cites: after "{copied}" '
            "the source ends; " + HOW_TO_COPY
        )
    return (
        f'this sentence is not copied from the source it cites: after "{copied}" the '
        f'source prints "{printed[count][1]}"; ' + HOW_TO_COPY
    )


# 50. The check. Only a sentence that cites copied text is looked at: a sentence that
#     cites a line of our own code is checked by the grounded check.
def check_copied(text: str, sources=()) -> list[Problem]:
    problems = []
    for index, paragraph in enumerate(split_paragraphs(text)):
        for sentence in quoted_sentences(paragraph, sources):
            cited = [source for source in cited_sources(sentence, sources) if source.untrusted]
            if not cited:
                continue
            written = copy_parts(TAG_GROUP.sub(" ", sentence))
            if len(written) < MIN_COPIED_PARTS:
                problems.append(Problem(index, first_words(sentence), TOO_SHORT_A_COPY))
                continue

            # 50a. the cited source that starts with most of the sentence
            best = None  # (parts copied, source text, its parts)
            for source in cited:
                copied_text = source.text.removeprefix(WEB_START)
                printed = copy_parts(copied_text)
                count = copied_from_start(written, printed)
                if best is None or count > best[0]:
                    best = (count, copied_text, printed)
            count, copied_text, printed = best

            # 50b. not a copy: say where the sentence leaves the source
            if count < len(written):
                reason = not_copied(written, printed, count)
                problems.append(Problem(index, written[count][1], reason))
                continue

            # 50c. it is a copy: look at its end
            if not ends_a_clause(copied_text, printed, count):
                problems.append(Problem(index, written[-1][1], STOPS_MID_CLAUSE))
            elif year_follows(printed, count):
                problems.append(Problem(index, written[-1][1], YEAR_CUT_OFF))
            elif list_goes_on(copied_text, printed, count):
                problems.append(Problem(index, written[-1][1], LIST_CUT_OFF))
    return problems


# 51. The shortest copy of a printed sentence that the check above accepts: the
#     sentence up to the first place where a copy may stop. Every other copy of the
#     sentence holds these words too. So when the shortest copy holds a word that is
#     refused, the sentence cannot be used at all (see report_industry_service).
def shortest_copy(sentence: str) -> str:
    printed = copy_parts(sentence)
    for count in range(MIN_COPIED_PARTS, len(printed)):
        if not ends_a_clause(sentence, printed, count):
            continue
        if year_follows(printed, count) or list_goes_on(sentence, printed, count):
            continue
        last = printed[count - 1]
        return sentence[:last[2] + len(last[1])]
    return sentence
