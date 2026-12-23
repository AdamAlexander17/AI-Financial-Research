# Evaluation of the document search on a real uploaded report.
# It asks every question from document_questions.json and checks whether the search
# brings a page that holds the answer. No LLM is called: the only cost is one very
# small embedding per question.
#
# Run it from the backend folder, with the id of the uploaded report:
#     python -m evals.run_document_eval 1

import json
import sys
from pathlib import Path

from app.core.database import SessionLocal
from app.models.user import User
from app.repositories import document_repository
from app.services import search_service

# 1. The questions and the pages that hold their answers
QUESTIONS_FILE = Path(__file__).parent / "document_questions.json"


# 2. The place of the first right page in the results (1 = at the top), or None
def rank_of_right_page(hits: list, pages: list[int]) -> int | None:
    for rank, hit in enumerate(hits, start=1):
        if hit.page_number in pages:
            return rank
    return None


# 3. Ask all questions and print one line for each, then the totals
def main(document_id: int) -> None:
    questions = json.loads(QUESTIONS_FILE.read_text(encoding="utf-8"))["questions"]

    db = SessionLocal()
    try:
        # 3a. the document, and the user who uploaded it (the search runs as that user)
        document = document_repository.get_document_for_job(db, document_id)
        if document is None:
            print(f"Document {document_id} was not found")
            return
        user = db.get(User, document.uploaded_by)

        found_first = 0
        found_any = 0
        total_tokens = 0

        for number, item in enumerate(questions, start=1):
            # 3b. the same search the chat tool uses, inside this one document
            hits = search_service.search_documents(
                db, user, item["question"], document_ids=[document_id]
            )
            rank = rank_of_right_page(hits, item["pages"])

            # 3c. count the result
            if rank == 1:
                found_first += 1
            if rank is not None:
                found_any += 1
            total_tokens += sum(hit.token_count for hit in hits)

            # 3d. one line: the place of the right page, and the pages the search brought
            place = f"place {rank}" if rank else "MISSED "
            pages = [hit.page_number for hit in hits]
            print(f"{number:>2}. {place} | wanted {item['pages']} | got {pages} | {item['question']}")
    finally:
        db.close()

    # 3e. the totals
    count = len(questions)
    print()
    print(f"Right page at the top:       {found_first} of {count}")
    print(f"Right page in the results:   {found_any} of {count}")
    print(f"Average tokens per question: {total_tokens // count}")


if __name__ == "__main__":
    if len(sys.argv) != 2 or not sys.argv[1].isdigit():
        print("Usage: python -m evals.run_document_eval <document id>")
    else:
        main(int(sys.argv[1]))
