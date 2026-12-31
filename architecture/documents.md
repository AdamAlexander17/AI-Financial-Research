# Documents: how it works

This page explains one component: uploaded documents. A user uploads a PDF, for example an annual report, and the backend turns it into small searchable pieces (chunks) that each know their page.

What happens with the chunks afterwards is on three other pages: [search](search.md) finds them for a question, [annual report values](annual-report.md) reads numbers from them, and the [business overview](business-overview.md) of a report is written from the annual report that is linked to the company.

Other components: [summary](summary.md), [peers](peers.md), [estimates](estimates.md), [financial upload](financial-upload.md), [exchange rate](exchange-rate.md), [report writer](report-writer.md), [business overview](business-overview.md). How they are connected: [README.md](README.md#2-the-components-and-how-they-are-connected).

## Contents

1. [What it does](#1-what-it-does)
2. [The routes](#2-the-routes)
3. [The flow, step by step](#3-the-flow-step-by-step)
4. [How the PDF is read and cut](#4-how-the-pdf-is-read-and-cut)
5. [How Qdrant and Docker fit in](#5-how-qdrant-and-docker-fit-in)
6. [Connected to](#6-connected-to)
7. [What is stored and where](#7-what-is-stored-and-where)
8. [What it costs](#8-what-it-costs)
9. [Rules the code always follows](#9-rules-the-code-always-follows)
10. [Known limits](#10-known-limits)
11. [Where to change what](#11-where-to-change-what)

## 1. What it does

- Takes a PDF of at most 30 MB and 700 pages.
- Reads the text of every page. Tables keep their columns. A page that is only a picture is read by OCR.
- Cuts the text into chunks of at most 400 tokens. A chunk never crosses a page, so every chunk has exactly one page number.
- Stores every chunk in the vector database (Qdrant) with two vectors: one for meaning, one for keywords.
- Keeps one organization's documents apart from every other organization's.
- Remembers which company a PDF is about, once a user or the annual report reader has said so.

## 2. The routes

Every route needs a login.

| Route | What it does | Service |
|---|---|---|
| `POST /documents` | Takes a PDF. Answers at once with `202` and status `processing`. Answers `200` when the organization already has the same file. | `document_service.upload_document()` |
| `GET /documents` | The documents of the user's organization. | `document_service.list_documents()` |
| `GET /documents/{id}` | One document with its status. `404` when it belongs to another organization. | `document_service.get_document()` |
| `DELETE /documents/{id}` | Deletes one document with its chunks and its file. Answers `204`. Only the person who uploaded it or an admin of the organization can do this (`403` otherwise). `409` while the file is still being read. | `document_service.delete_document()` |
| `PUT /documents/{id}/company` with `{"ticker": "INFY.NS"}` | Says which company the document is about. Only the person who uploaded it or an admin (`403` otherwise). The document must be `ready` and must name the company on its first 10 pages (`400` otherwise). | `document_company_service.link_company()` |
| `DELETE /documents/{id}/company` | Takes that link away. The document itself stays. Answers `200` with the document. | `document_company_service.unlink_company()` |

Every answer that shows a document also shows `company_id` and `company_ticker`. Both are empty until the document is linked. What the link is for, and its rules, are on the page of the [business overview](business-overview.md#2-linking-a-pdf-to-its-company).

A document has one of three statuses:

| Status | Meaning |
|---|---|
| `processing` | The background job is reading the file. |
| `ready` | The file was read and its chunks are in the search index. `chunk_count` says how many. |
| `failed` | Something went wrong. `error_message` says what. Uploading the same file again starts a new try. |

## 3. The flow, step by step

![Document upload](images/08-document-upload.png)

**Why a background job.** Reading a 270-page report takes a few minutes. The browser cannot wait that long, so the upload route answers at once and the work runs afterwards. The browser asks `GET /documents/{id}` again until the status changes.

**Why the file is saved on disk.** The background job runs after the request is over, so it needs the file from somewhere. The file is saved under its hash, never under the name the user gave it, so a file name can never point outside the upload folder.

**Why a hash.** The same bytes always give the same hash. If the organization uploads the same file twice, it is not read and not paid for twice.

**Deleting a document** removes three things, in this order: the chunks in Qdrant, the row in PostgreSQL, the file on disk. The chunks go first: if Qdrant cannot be reached, nothing is deleted and the user can try again (`503`). Numbers that were read from the document ([annual report values](annual-report.md)) are deleted with its row. After a delete the same file can be uploaded again as a new document.

**If the server stops in the middle.** The background job lives inside the server. When the server starts, every document that still says `processing` is marked `failed`, because its job cannot be running any more. The user can upload the file again.

## 4. How the PDF is read and cut

**Reading** (`pdf_service.py`):

- The text of every page is read. Rows of a table keep their columns, with ` | ` between the cells.
- Headers and footers that repeat on many pages are removed.
- Two page numbers are kept: the PDF page (position in the file) and the printed page (the number printed on the paper).
- A page that is only a picture is read by OCR, on the same machine, and marked `from_ocr`.
- Text is only rearranged when exactly the same letters and digits remain. A figure is never changed or lost.

**Cutting** (`chunk_service.py`): pieces of at most 400 tokens. A chunk never crosses a page. Text chunks overlap by 50 tokens. Every chunk of a table starts with the table title, so a row is never without its heading.

**Putting a page back together** (`join_pieces()` in the same file): the opposite way. It takes the chunks of one page and gives the lines of the page as they were printed, without the repeated title and without the overlap. A reader that counts rows needs this: the [shareholding pattern](shareholding.md) adds up the rows of a table, and a row that stands twice would be counted twice. A repeated line is taken out only when exactly the expected lines stand at the start of the chunk. On five stored reports (2,224 pages), cutting the joined page again gave the stored chunks on every page.

**Two vectors per chunk:**

| Vector | Made by | What it is good at | Cost |
|---|---|---|---|
| Dense (1536 numbers) | OpenAI `text-embedding-3-small` | Meaning: "stock of goods" finds "inventories" | Paid, very small |
| Sparse (words with weights) | `sparse_service.py`, plain Python | Exact words and figures: "32,900.69", "CSR" | Free |

Why two vectors are needed is explained in [search.md](search.md#4-why-hybrid-search).

## 5. How Qdrant and Docker fit in

![Qdrant and Docker](images/10-vector-database.png)

**What Qdrant is.** A vector database. PostgreSQL is good at rows and exact values; Qdrant is good at one question PostgreSQL cannot answer well: "which of these 666 pieces of text is closest to this question?" It stores every chunk as a point with two vectors and a payload.

**What Docker is for.** Qdrant is a server program. Docker runs it in a container: a closed box with the right version and everything it needs, so nothing has to be installed on the computer by hand. The file `docker-compose.yml` in the project root describes the container:

| Line in `docker-compose.yml` | Meaning |
|---|---|
| `image: qdrant/qdrant:v1.20.1` | A fixed version, so every computer runs the same Qdrant. |
| `ports: "127.0.0.1:6333:6333"` | The backend reaches Qdrant on port 6333. Only this computer can, not the network. |
| `volumes: qdrant_data:/qdrant/storage` | The data is kept in a Docker volume and stays when the container is stopped or removed. |
| `restart: unless-stopped` | The container starts again by itself when Docker starts, unless you stopped it yourself. Docker Desktop itself must be running. |

```powershell
docker compose up -d      # start Qdrant in the background
docker compose ps         # is it running?
docker compose stop       # stop it, the data stays
docker compose down -v    # remove it AND delete all stored chunks
```

**How the backend is connected.** Only `backend/app/integrations/vector_store_client.py` imports the `qdrant-client` package. The services call its plain functions and receive plain Python objects.

| Function | Used by | What it does in Qdrant |
|---|---|---|
| `ensure_collection()` | every function below | Creates the collection `document_chunks` on first use: a dense vector (1536 numbers, cosine), a sparse vector (with IDF), and an index on `organization_id` and `document_id`. |
| `save_chunks()` | `document_service.index_document()` | Writes the chunks in batches of 100. The id of a point is made from the document id and the chunk number, so writing again overwrites and never doubles. |
| `delete_document()` | `document_service` | Removes all chunks of one document of one organization. |
| `count_chunks()` | tests and checks | Counts the chunks of one document. |
| `search_chunks()` | `search_service` ([search.md](search.md)) | The hybrid search. |
| `get_page_text()` | `annual_report_service` ([annual-report.md](annual-report.md)) | All chunks of one page, joined in their order. |
| `get_pages_pieces()` | `shareholding_read_service` ([shareholding.md](shareholding.md)) | The chunks of every page of a range, in their order and not joined, with two marks of the page: is it a table page, was it read by OCR. The caller joins them with `join_pieces()`. |
| `get_pages_text()` | `document_company_service` (the first pages, for the name check of a link, see [business-overview.md](business-overview.md#2-linking-a-pdf-to-its-company)) | The same for several pages that follow each other, in one request: one text for every page. |

**The address of a local Qdrant.** `QDRANT_URL` is `http://localhost:6333` by default. On Windows the name `localhost` is tried as IPv6 first, and `docker-compose.yml` publishes the port on IPv4 only (`127.0.0.1:6333`). The client of Qdrant opens a new connection for every request, so every request waited about 2 seconds for the IPv6 try to fail. Measured on the development machine (29 Dec 2026): 2.05 seconds for one request with `localhost`, 0.02 seconds with `127.0.0.1`. So `local_address()` in `vector_store_client.py` connects to `127.0.0.1` when the setting says `localhost`. Any other host stays as it is written.

**When Docker is not running.** Any failure in `vector_store_client.py` becomes a `VectorStoreError`. An upload then ends as `failed` with the message "The search index is not available. Please try again later." Login, chat, company data and web search keep working.

**Tests.** They set `QDRANT_URL` to `:memory:`. The same client then runs a small Qdrant inside the test process, new and empty for every test. No Docker is needed and nothing is left behind.

## 6. Connected to

| Direction | Component | What for |
|---|---|---|
| uses | OpenAI | The dense vector of every chunk (`embedding_service.py`). Budget-checked and recorded. |
| uses | Qdrant | Stores the chunks. |
| uses | PostgreSQL | The document row: hash, status, counts. |
| used by | [Search](search.md) | Searches the chunks for a question. |
| used by | [Annual report values](annual-report.md) | Reads whole pages of a document that is `ready`. After it proved numbers on them, it links the document to the company. |
| used by | [Business overview](business-overview.md) | Takes the newest `ready` document that is linked to the company, and reads the first pages of a document for the name check of a link. |

Reading and storing a PDF depends on no other component of the app. It is the foundation the other document features stand on. The two link routes are in the same router, but their service (`document_company_service.py`) belongs to the business overview: it looks the company up through the [summary](summary.md).

## 7. What is stored and where

| What | Where | Notes |
|---|---|---|
| The PDF file | `uploads/<organization id>/<hash>.pdf` | Not in git. |
| The document row | PostgreSQL, table `documents` | Status, page count, empty pages, OCR pages, chunk count. Unique per organization and hash. `company_id`: the company the PDF is about, empty until it is linked. |
| The chunks | Qdrant, collection `document_chunks` | Dense vector, sparse vector and payload. |
| Tokens and cost | PostgreSQL, table `llm_usage` | Purpose `document_chunks`. |

The payload of a chunk in Qdrant: `organization_id`, `document_id`, `chunk_index`, `page_number`, `printed_page`, `text`, `token_count`, `has_table`, `from_ocr`.

PostgreSQL and Qdrant are linked by `organization_id` and `document_id`, which are in the payload of every point. OpenAI only makes the dense vectors; Qdrant never calls OpenAI.

## 8. What it costs

Measured on one real 270-page annual report.

| Step | Tokens | Cost |
|---|---|---|
| Upload: embedding of 666 chunks | about 218,000 | about $0.0044, once |

Every embedding call checks the budget first (`LLM_BUDGET_USD`) and is recorded in `llm_usage`. No LLM is called during an upload.

## 9. Rules the code always follows

- **Organizations are separated.** Every chunk carries its `organization_id`, taken from the login. A document of another organization answers `404`.
- **Figures are never changed.** Reading and chunking only move text.
- **OCR is marked.** A chunk from a scanned page is flagged, because OCR can misread a figure.
- **Cost is bounded.** Limits on file size (30 MB), pages (700) and OCR pages (40).
- **File names are untrusted.** The file is stored under its hash.
- **Logs carry no content.** Only counts and ids are logged, never the document text.
- **Tests never call a paid service.** The embedding API is replaced by a clearly labelled fake, and Qdrant runs in memory.

## 10. Known limits

- Tested on the report of one company only.
- OCR was tested on clean page pictures, not on real scans. On those it read 198 of 201 figures correctly, so figures from OCR pages need a check in the file.
- Complex tables and infographic pages can be read in an order a person would not choose.
- The background job runs inside the server. With more than one server process a job queue will be needed.
- A code change during an upload restarts the development server (`--reload`) and stops the job. The document is then marked `failed` at the start and can be uploaded again.
- Qdrant in memory (tests) and Qdrant in Docker are not identical in every detail.

## 11. Where to change what

| I want to... | Open |
|---|---|
| Change the upload limits (size, pages, OCR pages) | the limits at the top of `backend/app/services/pdf_service.py` |
| Change how a PDF page is read | `backend/app/services/pdf_service.py`, `pdf_layout_service.py`, `ocr_service.py` |
| Change the chunk size or the overlap | `CHUNK_TOKENS`, `OVERLAP_TOKENS` in `backend/app/services/chunk_service.py` |
| Change the embedding model or its price | `EMBEDDING_MODEL`, `EMBEDDING_DIMENSIONS`, `EMBEDDING_PRICE_PER_MILLION` in `.env` |
| Change the keyword weights | `backend/app/services/sparse_service.py` |
| Change who may delete a document | `backend/app/services/document_service.py` |
| Change who may link a document to a company, or the name check of a link | `backend/app/services/document_company_service.py`, see [business-overview.md](business-overview.md) |
| Change the vector database | only `backend/app/integrations/vector_store_client.py` |

After a change to the chunk size or the embedding model, the documents must be read again, because the stored chunks were made with the old values.
