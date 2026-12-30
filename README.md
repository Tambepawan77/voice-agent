# Voice AI Agent for repair visit confirmation
Text simulation of the phone call. Mock data only; no real numbers are called.

## Setup
    python -m venv .venv && source .venv/bin/activate
    pip install -r requirements.txt
    docker compose up -d
    cp .env.example .env       # add Groq and LangSmith keys
    python main.py             # all scenarios, writes RESULTS.md
    python main.py --review    # same, with a human reviewing paused cases
    python main.py live 1      # you type the key press and reply
    python main.py fail        # deliberate failure for the failed trace
Without Docker MongoDB, set `MONGO_URL=mock`. With `MODEL=` empty, keyword rules replace the LLM.

## Flow
```mermaid
flowchart TD
  S([visit]) --> C[Calling agent]
  C -->|1 or 3| D[Detail agent + FAQ RAG]
  C -->|2, no answer, wrong key, opted out| X[Decision agent]
  D --> X
  X -->|clear| E([end])
  X -->|unclear, urgent, full, unknown| H[Human handoff: interrupt] --> E
```
The waiting list is filled once, after all calls, so every freed slot is known.

## Decisions
- No answer: one retry. Wrong key: up to 3 attempts. Then a human, and the slot is held.
- Cancel or "not home": slot freed. Full slot: old booking kept, never overbooked.
- Urgent words, opt-out, "not home" and unsure words are checked by rules even in LLM mode.
- Waiting list bookings are `offer_pending` until the customer confirms.
- `tentative` means booked but not yet confirmed; staff must check before dispatch.

## Why two databases
- PostgreSQL: customers, visits, technicians, waiting list, responses and schedule are related
  and need transactions. `UNIQUE (technician_id, visit_date, slot)` blocks double booking.
- MongoDB: transcripts, extracted JSON and decision logs vary in shape and are read as documents.

## Demo queries
Schema: `schema.sql`. Schedule by technician: `SCHEDULE_SQL` in `db.py`.
Cases sent to a human: `db.decisions.find({needs_human: true})`
One saved document: `db.extractions.findOne()`

## RAG
`faq.md` is split by line and searched with BM25 (keyword search, no embedding API needed).
The model answers only from the 3 retrieved lines, otherwise the case goes to a human.

## Limits
Text only (no telephony or speech-to-text). BM25 is weak for Hindi questions against an
English FAQ. The human review checkpoint is in memory and is lost on restart.
The database is reset on every run, including the opt-out flag.
