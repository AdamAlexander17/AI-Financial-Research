# This file turns the source tags of a finished report into short footnote numbers.
# While the text is written and checked, every number carries the tag of its source
# line, such as [S96]. That is right for the check, but hard to read:
#     "rose [S96] from 2,325.32 crore [S53] in FY2023 [S53] to 2,426.77 crore [S40]"
# A reader wants to know where the numbers come from, not which line of ours held them.
# So after the check has passed, the footnotes are numbered by origin:
#     "rose from 2,325.32 crore in FY2023 to 2,426.77 crore [1]"
#     [1] Calculated by this app from: Screener Excel (uploaded)
# The exact source lines are kept with every footnote, so each number can still be
# traced. Only tags and spaces are changed, never a word or a number of the text.

# 1. Imports
import re
from dataclasses import dataclass, field

from app.services.report_check_service import (
    SENTENCE_BREAK,
    TAG_GROUP,
    TAG_NAME,
    Source,
    is_compare_word,
    split_paragraphs,
)


# 2. One footnote of the report: one origin, and the source lines of it that were used
@dataclass
class Citation:
    number: int
    origin: str
    lines: list[str] = field(default_factory=list)


# 3. A footnote mark in the finished text: [1] or [1, 2]
MARK = re.compile(r"\[\d+(?:, \d+)*\]")

#    The end of a sentence: a full stop, ! or ? followed by a space
SENTENCE_END = re.compile(r"[.!?]\s")


# 4. A dropped mark leaves two spaces, or a space in front of a comma: tidy that
def tidy_spaces(text: str) -> str:
    text = re.sub(r" {2,}", " ", text)
    text = re.sub(r" ([,.;:])", r"\1", text)
    return text.strip()


# 5. Drop a mark when the very same mark comes again later in the same sentence.
#    The last one stays, so the sentence still names its source.
def drop_repeated_marks(paragraph: str) -> str:
    marks = list(MARK.finditer(paragraph))
    result = ""
    position = 0
    for index, mark in enumerate(marks):
        # 5a. Is the next mark the same, with no sentence end in between?
        keep = True
        if index + 1 < len(marks):
            following = marks[index + 1]
            between = paragraph[mark.end() : following.start()]
            if mark.group() == following.group() and not SENTENCE_END.search(between):
                keep = False

        # 5b. Copy the text in front of the mark, and the mark only when it is kept
        result += paragraph[position : mark.start()]
        if keep:
            result += mark.group()
        position = mark.end()
    result += paragraph[position:]
    return tidy_spaces(result)


# 5c. A mark belongs behind the number it stands for, not in the middle of a phrase.
#     The check needs the tag right after a comparing word: "is below [S166] the peer
#     median of 24.63 [S150]". As footnote marks that reads "is below [3] the peer
#     median of 24.63 [8]". Such a mark is taken out and its numbers are added to the
#     next mark of the same sentence: "is below the peer median of 24.63 [3, 8]".
#     When no later mark follows in the sentence, it goes to the end of the sentence.
NUMBER_WORDS_BACK = 2  # a number within this many words in front means: well placed


def stands_in_mid_phrase(before: str, after: str) -> bool:
    # a word must follow the mark; in front of a comma or a full stop it is fine
    if not re.match(r"\s*[A-Za-z]", after):
        return False
    # a number in front ("2,611.59 crore", "FY2026", "15.04%") means it is well placed
    # earlier marks are taken out first: the 4 of "[3, 4], below" is not a number of the text
    words = MARK.sub(" ", before).split()
    # right behind a comparing word it is always in mid-phrase: "of 7.22%, below [4] HCL ..."
    if words and is_compare_word(words[-1].strip(",;:")):
        return True
    last_words = " ".join(words[-NUMBER_WORDS_BACK:])
    return not re.search(r"\d", last_words)


def settle_sentence(sentence: str) -> str:
    marks = list(MARK.finditer(sentence))
    waiting = []  # numbers of the marks that were taken out
    result = ""
    position = 0
    for mark in marks:
        numbers = [int(number) for number in re.findall(r"\d+", mark.group())]
        result += sentence[position : mark.start()]
        position = mark.end()

        if stands_in_mid_phrase(sentence[: mark.start()], sentence[mark.end() :]):
            waiting += numbers
            continue

        joined = sorted(set(waiting + numbers))
        waiting = []
        result += "[" + ", ".join(str(number) for number in joined) + "]"

    rest = sentence[position:]
    if waiting:
        # no later mark in this sentence: the mark goes to the end of the sentence,
        # in front of its full stop
        ending = re.search(r"[.!?:;]*\s*$", rest).group()
        words = rest[: len(rest) - len(ending)]
        joined = sorted(set(waiting))
        rest = words + " [" + ", ".join(str(number) for number in joined) + "]" + ending
    return result + rest


#     A mark that was written behind the full stop ("... currencies. [6]") belongs in
#     front of it ("... currencies [6].")
MARK_AFTER_STOP = re.compile(r"([.!?])\s*(\[\d+(?:, \d+)*\])(?=\s+[A-Z]|\s*$)")


#     The same for a whole paragraph, sentence by sentence
def settle_marks(paragraph: str) -> str:
    paragraph = MARK_AFTER_STOP.sub(r" \2\1", paragraph)
    result = ""
    start = 0
    for end in SENTENCE_BREAK.finditer(paragraph):
        result += settle_sentence(paragraph[start : end.start()]) + end.group()
        start = end.end()
    result += settle_sentence(paragraph[start:])
    return tidy_spaces(result)


# 6. Replace the tags of all sections by footnote numbers.
#    texts: section key -> checked text. sources: every source of the report.
#    Returns the new texts and the footnotes, numbered in the order they are first used.
def number_citations(texts: dict, sources: list[Source]) -> tuple[dict, list[Citation]]:
    by_tag = {}
    for source in sources:
        by_tag[source.tag] = source

    numbers = {}    # origin -> footnote number
    citations = []
    new_texts = {}
    for key, text in texts.items():
        new_paragraphs = []
        for paragraph in split_paragraphs(text):
            # 6a. Walk through the groups of tags and write the numbers in their place
            result = ""
            position = 0
            for group in TAG_GROUP.finditer(paragraph):
                group_numbers = []
                for tag in TAG_NAME.findall(group.group()):
                    # a tag without a source cannot be shown; the check refuses such
                    # tags, so this is only a second lock
                    if tag not in by_tag:
                        continue
                    source = by_tag[tag]

                    # 6b. An origin gets its number the first time it is used
                    if source.origin not in numbers:
                        numbers[source.origin] = len(numbers) + 1
                        citations.append(Citation(numbers[source.origin], source.origin))
                    number = numbers[source.origin]

                    # 6c. Keep the source line with its footnote, once
                    citation = citations[number - 1]
                    if source.text not in citation.lines:
                        citation.lines.append(source.text)
                    if number not in group_numbers:
                        group_numbers.append(number)

                result += paragraph[position : group.start()]
                if group_numbers:
                    written = ", ".join(str(number) for number in sorted(group_numbers))
                    result += f"[{written}]"
                position = group.end()
            result += paragraph[position:]

            # 6d. Marks in the middle of a phrase join the next one. After that many
            #     marks of one sentence carry the same numbers: keep the last
            new_paragraphs.append(drop_repeated_marks(settle_marks(result)))
        new_texts[key] = "\n\n".join(new_paragraphs)
    return new_texts, citations
