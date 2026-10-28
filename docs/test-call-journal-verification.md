# Test-call journal

The existing rehearsal journal records lead transcripts, manager transcripts and
technical errors. This change adds regression coverage and prevents whitespace-only
messages from becoming empty stored events after normalization.

## API workflow

- `POST /api/v1/calls/test-session` starts a rehearsal and returns its call ID.
- `POST /api/v1/calls/test-sessions/{call_id}/events` stores a transcript or error.
- `POST /api/v1/calls/test-sessions/{call_id}/finish` records completion or failure.
- `GET /api/v1/calls/test-sessions` lists the current organization's rehearsals.
- `GET /api/v1/calls/test-sessions/{call_id}` returns the prompt and dated events.

Event text is limited to 6,000 characters and whitespace is normalized. Empty or
whitespace-only events are rejected. Journal access requires `leads.read`; calls
belonging to another organization return 404 and do not accept events.

## Verification

Run from `backend`:

```powershell
python -m pytest tests/test_call_journal.py -q
```

The tests use a disposable in-memory SQLite database and make no external AI or
telephone requests. They verify persisted replies from both speakers, timestamps,
technical errors, failure status, list counts, organization isolation, permission
checks and input validation. The journal implementation predates this change; this
commit records its verification and the blank-event fix.
