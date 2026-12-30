# Integration design
```mermaid
flowchart LR
  B[Booking platform] -->|"webhook: visit.booked / changed"| A[Agent API]
  A --> Q[Job queue] --> G[LangGraph worker]
  G <-->|call / speech| T[Twilio or Exotel]
  T -->|"webhook: call.status, keypress"| A
  G --> P[(PostgreSQL)]
  G --> M[(MongoDB)]
  G -->|PATCH visit status| B
  G --> H[Human review dashboard]
```
**APIs** `POST /webhooks/booking`, `POST /webhooks/telephony`, `GET /schedule?date=`,
`GET /reviews`, `POST /reviews/{id}/resolve`. Outbound: `PATCH /bookings/{id}` on the platform.

**Tables** customers (do_not_call), visits, technicians, waiting_list, call_responses, schedule.
Production adds `webhook_events(event_id UNIQUE)` and `outbox(id, payload, sent_at)`.

| Failure | Handling |
|---|---|
| Duplicate or late webhook | Verify signature, dedupe by event_id, ignore older versions |
| Telephony down or no answer | Retry with backoff inside calling hours, then human |
| LLM timeout or bad JSON | Retry twice, then rule checks and human |
| Booking API down | Keep in outbox and retry with an idempotency key; alert |
| Two workers want one slot | Database UNIQUE constraint; loser tries next technician |
| Worker crash | Postgres LangGraph checkpointer resumes by thread_id |
| Urgent case not picked up | Escalate alert after a few minutes |
