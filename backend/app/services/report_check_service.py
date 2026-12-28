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


# 3. One thing the check did not accept
@dataclass
class Problem:
    paragraph: int  # which paragraph of the text (0 is the first)
    number: str     # the number as the LLM wrote it
    reason: str     # why it was not accepted


# 4. Patterns
#    a date like 2026-03-31
DATE_PATTERN = re.compile(r"\d{4}-\d{2}-\d{2}")
#    a number like 5, 12.5 or 2,270.12
NUMBER_PATTERN = re.compile(r"\d[\d,]*(?:\.\d+)?")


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
    # 26f-2. and every number must stand with its owner (see check_owners below)
    return problems + check_owners(text, sources)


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


#      Whose number is this in one source line? An empty set means: the line does not say.
def owners_in_source(source: Source, key, company_name: str) -> set:
    # an Order line names every company in front of its number
    if source.text.startswith(ORDER_START):
        owners = set()
        for name, value in order_entries(source):
            if value == key:
                owners.add(OWN if name == company_name else name)
        return owners

    # a Comparison line: the number of the company stands in front of "is above",
    # the number of the median or of the peer behind it
    if source.text.startswith(COMPARISON_START):
        owners = set()
        for words, kind in LINE_SAYS:
            if not words.startswith(" is ") or words not in source.text:
                continue
            left, right = source.text.split(words, 1)
            left_numbers = NUMBER_PATTERN.findall(left)
            right_numbers = NUMBER_PATTERN.findall(right)
            if left_numbers and number_key(left_numbers[-1]) == key:
                owners.add(OWN)
            if right_numbers and number_key(right_numbers[-1]) == key:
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


# 26i. The check
def check_owners(text: str, sources: list[Source]) -> list[Problem]:
    company_name = company_name_of(sources)
    if not company_name:
        return []  # without the company line nobody can say which numbers are its own

    by_tag = {}
    peer_words = {}  # the word a peer is known by -> the names of the peers with that word
    for source in sources:
        by_tag[source.tag] = source
        if source.who and source.who != "median":
            peer_words.setdefault(name_word(source.who), set()).add(source.who)
    own_word = name_word(company_name)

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
                    f"but the sentence gives it to {shown_owner(said)}"
                )
                problems.append(Problem(index, written, reason))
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
        if REASON_IN_SOURCE.search(source.text):
            return True
    return False


#     What the cited lines of a sentence say, in small letters and with the names
#     covered: a word of a company name is not something a line "says"
def cited_text(sentence: str, sources, with_names: bool = False) -> str:
    lines = " ".join(source.text for source in cited_sources(sentence, sources))
    if with_names:
        return lines.lower()
    return hide_names(lines, sources).lower()


def check_words(text: str, sources=()) -> list[Problem]:
    problems = []
    for index, paragraph in enumerate(split_paragraphs(text)):
        hidden = hide_names(paragraph, sources)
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
        for position, written in describing_words(hidden):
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
