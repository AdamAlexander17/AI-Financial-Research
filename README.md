# AI Financial Research

AI-powered financial research and business intelligence platform.

## Setup

1. Create a virtual environment and install packages:

   ```powershell
   cd backend
   python -m venv venv
   .\venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

2. Create two PostgreSQL databases:

   ```powershell
   psql -U postgres -c "CREATE DATABASE ai_financial_research;"
   psql -U postgres -c "CREATE DATABASE ai_financial_research_test;"
   ```

3. Copy `.env.example` to `.env` and fill in the values.

4. Create the tables:

   ```powershell
   alembic upgrade head
   ```

## Run

```powershell
cd backend
uvicorn app.main:app --reload
```

API docs: http://127.0.0.1:8000/docs

## Test

```powershell
cd backend
python -m pytest -v
```

## Project Structure

- `backend/app/api` - routes
- `backend/app/services` - business logic
- `backend/app/repositories` - database queries
- `backend/app/models` - database tables
- `backend/app/schemas` - request and response shapes
- `backend/app/core` - config, database, security
- `backend/alembic` - database migrations