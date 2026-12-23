# Turns text into embeddings with the OpenAI API.
# An embedding is a list of numbers that stands for the meaning of a text.
# Two texts with a similar meaning get similar numbers, and that is how search by meaning works.
# This is the only file that talks to the embedding API.

# 1. Imports
import logging
from dataclasses import dataclass

from openai import OpenAI, OpenAIError

from app.core.config import settings

logger = logging.getLogger("app.embeddings")

# 2. Settings
# how many texts we send in one request: fewer requests are faster,
# but one request must not become too large
BATCH_SIZE = 100


# 3. The result of embedding some texts
#    vectors = one list of numbers for every text, in the same order as the texts
#    tokens  = how many tokens OpenAI counted (this is what we pay for)
@dataclass
class EmbeddingResult:
    vectors: list[list[float]]
    tokens: int
    model: str


# 4. Error when the embeddings could not be made
class EmbeddingError(Exception):
    pass


# 5. The OpenAI client
def get_client() -> OpenAI:
    return OpenAI(
        api_key=settings.openai_api_key,
        timeout=settings.llm_timeout_seconds,
        max_retries=2,
    )


# 6. Make the embeddings of a list of texts
def embed_texts(texts: list[str]) -> EmbeddingResult:
    # 6a. nothing to do: do not call the API at all
    if not texts:
        return EmbeddingResult(vectors=[], tokens=0, model=settings.embedding_model)

    client = get_client()
    vectors = []
    tokens = 0

    # 6b. send the texts in groups of BATCH_SIZE
    for start in range(0, len(texts), BATCH_SIZE):
        batch = texts[start : start + BATCH_SIZE]
        try:
            response = client.embeddings.create(model=settings.embedding_model, input=batch)
        except OpenAIError as error:
            # log the kind of error only: the message of the API is not for the user
            logger.warning("embedding call failed", extra={"data": {"error": type(error).__name__}})
            raise EmbeddingError("The embeddings could not be made") from error

        # 6c. the API gives every vector the position of its text: put them in that order
        rows = sorted(response.data, key=lambda row: row.index)
        if len(rows) != len(batch):
            raise EmbeddingError("The embedding service returned the wrong number of results")
        for row in rows:
            # 6d. a vector of the wrong length cannot be stored in our collection
            if len(row.embedding) != settings.embedding_dimensions:
                raise EmbeddingError("The embedding service returned a vector of the wrong size")
            vectors.append(list(row.embedding))

        tokens += response.usage.total_tokens

    return EmbeddingResult(vectors=vectors, tokens=tokens, model=settings.embedding_model)