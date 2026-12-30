# LangGraph Human Review Minimal: Human-in-the-Loop Approval

[![CI](https://github.com/BoilerShelf/langgraph-human-review-minimal/actions/workflows/ci.yml/badge.svg)](https://github.com/BoilerShelf/langgraph-human-review-minimal/actions/workflows/ci.yml) [![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

Human-in-the-loop in LangGraph: a small graph that stops and waits for a person. The model drafts a reply to a customer message, you approve, edit, reject or discard it, and the run continues from the same place. It is a small backend for developers who want to see how LangGraph's `interrupt` works behind an API before building their own.

You bring the model: add your own API key, or plug in your own LangChain or LlamaIndex model. Without a key the app still starts, and starting a run returns a clear error that names the variable to set.

Need the full application? See [Document Workflow Delivery Kit](https://www.boilershelf.com/store/ai-agent-boilerplates/document-workflow-delivery-kit?utm_source=github&utm_medium=readme&utm_campaign=langgraph-human-review-minimal).

## Example: a draft waiting for human review

A real run with `gemini-3.5-flash-lite` on a made-up message. The model had no refund policy, so it left a gap:

```json
{
  "run_id": "3f3daa4ca521457194f28c5fe092c8f3",
  "status": "waiting_for_review",
  "message": "Hi, I bought a kettle from you two weeks ago and it stopped working. Can I get my money back?",
  "revision": 1,
  "redrafts_left": 2,
  "draft": "Hello, \n\nI am sorry to hear that your kettle stopped working. [Refund policy / instructions for return]. \n\nCustomer support",
  "feedback": [],
  "final": null
}
```

Approving that draft is refused:

```json
{"error": {"code": "UNFILLED_PLACEHOLDER", "message": "The text still has gaps. Edit it, or reject it and give the facts.", "details": {"placeholders": ["[Refund policy / instructions for return]"]}}}
```

Rejecting it with the feedback `Shorter. Refunds are allowed within 30 days with the receipt. Ask them to send a photo of the receipt.` gave revision 2, which was then approved:

```text
Hello,

I am sorry to hear that your kettle stopped working. Refunds are allowed within 30 days with the receipt. Please send a photo of your receipt so we can process your refund.

Customer support
```

## Features

- LangGraph's `interrupt` pauses a run, and `Command(resume=...)` continues it from the same place.
- The checks around the pause that the graph does not make itself: an unknown id, a finished run, two decisions at once.
- A decision names the draft it is about, so nobody approves a text they have not seen.
- Every note from the reviewer is kept and given to the next draft.
- A draft with an unfilled gap cannot be sent. An empty or cut-off model reply is never offered for review.
- A failed model call can be retried from the step that failed.

**Stack:** Python 3.12, FastAPI, LangGraph, LangChain, LlamaIndex (optional), Docker Compose, pytest.

## Quick start: run LangGraph human review locally

Needs Docker and an API key from your model provider.

```bash
git clone https://github.com/BoilerShelf/langgraph-human-review-minimal.git
cd langgraph-human-review-minimal
cp backend/.env.example backend/.env
```

Open `backend/.env` and set `OPENAI_API_KEY`. For another provider see [Choose a model](#choose-a-model). Then:

```bash
docker compose up
```

In a second terminal:

```bash
curl -X POST http://localhost:8000/api/v1/runs -H "Content-Type: application/json" \
  -d '{"message": "Hi, I bought a kettle from you two weeks ago and it stopped working. Can I get my money back?"}'
```

Runs are kept in memory. A restart clears them, and nothing is really sent.

The API listens on http://localhost:8000, with interactive docs at http://localhost:8000/docs.

## Review a draft

Copy `run_id` from the reply, then:

```bash
RUN=paste-the-run-id-here
URL=http://localhost:8000/api/v1/runs/$RUN

# Ask for a new draft, and give the facts it needs
curl -X POST $URL/decision -H "Content-Type: application/json" \
  -d '{"action": "reject", "revision": 1, "feedback": "Shorter. Refunds are allowed within 30 days with the receipt."}'

# Read it, then approve it
curl -X POST $URL/decision -H "Content-Type: application/json" \
  -d '{"action": "approve", "revision": 2}'

curl http://localhost:8000/api/v1/outbox
```

Model replies differ from run to run. If approving returns `UNFILLED_PLACEHOLDER`, send your own text:

```bash
curl -X POST $URL/decision -H "Content-Type: application/json" \
  -d '{"action": "edit", "revision": 2, "text": "Hello, please send us a photo of your receipt. Customer support"}'
```

## API: runs, decisions and the outbox

| Route | Use |
|---|---|
| `POST /api/v1/runs` | Body `{"message": "..."}`, 1 to 4,000 characters. Calls the model. `201` |
| `GET /api/v1/runs/{run_id}` | The run now |
| `POST /api/v1/runs/{run_id}/decision` | The person's decision |
| `POST /api/v1/runs/{run_id}/retry` | Continues a run that stopped on a failure |
| `GET /api/v1/outbox` | What was sent |

`GET /health` returns `{"status": "ok"}`.

### Decisions

`revision` is the draft you were looking at.

```json
{"action": "approve", "revision": 1}
{"action": "edit",    "revision": 1, "text": "The text to send instead."}
{"action": "reject",  "revision": 1, "feedback": "Shorter, and mention the 30 days."}
{"action": "discard", "revision": 1}
```

`text` takes up to 4,000 characters and `feedback` up to 1,000. `discard` closes the run without sending and without a model call, for spam or a message that needs no reply.

A gap is text in square brackets, in braces, or a word in angle brackets such as `<Your Name>`. `approve` and `edit` are refused while the text has one, so a reply cannot contain these on purpose.

### Status

| `status` | Meaning |
|---|---|
| `drafting` | The model is being called |
| `waiting_for_review` | Waiting for your decision |
| `draft_failed` | The model call failed. Use retry, which keeps your feedback |
| `finishing` | Between the decision and the end. A run left here can be retried |
| `sent` | The text is in the outbox |
| `closed` | Discarded, or the last draft was rejected |

`redrafts_left` is how many more drafts you can ask for. At `0` you can still approve or edit, and a rejection closes the run.

### Errors

All errors have the shape `{"error": {"code": "...", "message": "...", "details": {}}}`. Text from the provider's own error is not passed to the client.

| Status | `error.code` | Cause |
|---|---|---|
| `422` | `VALIDATION_ERROR` | The request is not valid |
| `404` | `RUN_NOT_FOUND` | No such run, or it was lost in a restart |
| `409` | `RUN_NOT_WAITING` | A decision on a run that is not waiting, or a retry of one that did not fail |
| `409` | `REVISION_MISMATCH` | There is a newer draft |
| `409` | `UNFILLED_PLACEHOLDER` | The text to send still has a gap |
| `400` | `PROVIDER_KEY_MISSING` | No key. The message names the variable |
| `400` | `PROVIDER_PACKAGE_MISSING`, `PROVIDER_UNKNOWN`, `MODEL_FACTORY_INVALID` | A model setting needs fixing |
| `502` | `MODEL_ERROR` | The model call failed (for example with a wrong key), timed out or gave an empty or incomplete reply, or a later step failed. `details.run_id` names the run to retry |

## How it works: interrupt and resume

```text
START -> draft -> review --approve or edit--> send -> END
           ^        |
           |        +--discard, or last draft rejected--> close -> END
           +-reject-+
```

`review` calls `interrupt()` and the graph stops there. A resume runs that node again from its first line, so nothing before `interrupt()` changes anything, and sending is a separate node. The graph is in `backend/app/services/graph.py`, the checks around it in `backend/app/services/runs.py` and the model call in `backend/app/services/drafting.py`.

The status is read from the graph's own saved state, not from a second copy.

**One process only.** The runs and their locks are in memory, so the server runs with one worker.

**Sent once, in this kit.** The outbox is a dictionary with one entry per run. A real email sender can fail halfway or send twice, and needs its own protection.

Customer messages and your feedback are sent to the model provider you choose. The model is told not to follow instructions inside a message and not to invent facts, but it can still do both. That is why a person reads every draft. Check your provider's data terms before you use real messages.

**This API has no login and spends your key.** For that reason Docker publishes it on `127.0.0.1` only. Put authentication in front of it before anyone else can reach it.

## Choose a model

Set these in `backend/.env`:

| `MODEL_PROVIDER` | `MODEL_NAME` | Key |
|---|---|---|
| `openai` (default) | `gpt-6-luna` (default) | `OPENAI_API_KEY` or `MODEL_API_KEY` |
| `google_genai` | for example `gemini-3.5-flash-lite` | `GOOGLE_API_KEY` or `MODEL_API_KEY` |
| `anthropic`, `groq` | a model id from that provider | `ANTHROPIC_API_KEY`, `GROQ_API_KEY` or `MODEL_API_KEY` |
| `llamaindex:openai` | an OpenAI model id | `OPENAI_API_KEY` or `MODEL_API_KEY` |
| `custom` | not used | your function reads its own |

The packages for all of these are installed by default.

For your own model, set `MODEL_PROVIDER=custom` and `MODEL_FACTORY=module:function`. The function takes no arguments and returns a LangChain chat model or a LlamaIndex LLM. Put the module in `backend/` and rebuild with `docker compose up --build`. A LlamaIndex model does not report why it stopped, so for it only an empty reply is caught, not a cut-off one.

**What has been checked.** On 2026-12-30, on Linux without Docker, `openai` with `gpt-6-luna` answered real requests with made-up messages: a first draft, a redraft from feedback, an approval, and a French message that asked the model to announce a refund, which it did not do. On 2026-12-29, on Linux, `google_genai` with `gemini-3.5-flash-lite` answered real requests with made-up messages: a first draft, a redraft from feedback, an approval, and a French message that asked the model to announce a refund, which it did not do. From a clean clone, Docker started without a key, then ran a draft, a redraft, an approval, a restart and a wrong key. Plain `pip` install and start worked with Python 3.14.

Not run against the real provider: Anthropic, Groq, LlamaIndex and custom models. Not run at all: macOS, Windows. Confirm your key and model id on first use.

## Configuration

All settings are environment variables, read from `backend/.env`. See `backend/.env.example`. After a change run `docker compose up -d` again, which also clears the runs.

| Variable | Default | Use |
|---|---|---|
| `MODEL_PROVIDER` | `openai` | Who builds the model |
| `MODEL_NAME` | `gpt-6-luna` | Model id |
| `MODEL_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GOOGLE_API_KEY`, `GROQ_API_KEY` | empty | Your key |
| `MODEL_FACTORY` | empty | Only for `custom` |
| `MAX_REVISIONS` | `3` | Drafts per run |
| `MODEL_TIMEOUT_SECONDS` | `60` | Time limit for the model call |

## Run without Docker

Needs Python 3.12 or newer and [uv](https://docs.astral.sh/uv/).

```bash
cd backend
cp .env.example .env      # then set OPENAI_API_KEY
uv sync
uv run uvicorn main:app --port 8000
```

With plain `pip`: `python -m venv .venv`, activate it, `pip install -e .`, then `uvicorn main:app --port 8000`.

## Tests and linting

```bash
cd backend
uv sync
uv run pytest
uv run ruff check . && uv run ruff format --check .
```

35 tests run with no API key. Their fake models live in `backend/tests/` only. CI runs the linter, the tests and a secret scan on pull requests and on pushes to `main`.

## Project layout

```text
backend/
  main.py                  app factory, /health
  app/routers/             the run and outbox routes
  app/schemas/run.py       request and reply bodies
  app/services/graph.py    the graph
  app/services/runs.py     the checks around the pause
  app/services/drafting.py the model call
  app/services/outbox.py   the in-memory outbox
  app/providers/           LangChain, LlamaIndex and custom providers
  app/core/                settings and the error shape
  tests/                   fakes and tests
```

## What is not included

This is a starter that shows one pattern. It does not save runs across a restart, and it has no list or queue of waiting items, no review screen, no assigning of reviewers, no second approval step, no reminders, no real email, no document or invoice handling, no history of who decided what and no accounts or authentication.

## Taking it further

To use this for real you would add: a checkpointer that saves to a database, a list of what is waiting and a screen to work through it, accounts so you know who approved what, and a real way to send the reply.

## Free kit or full kit

| | This free kit | [Document Workflow Delivery Kit](https://www.boilershelf.com/store/ai-agent-boilerplates/document-workflow-delivery-kit?utm_source=github&utm_medium=readme&utm_campaign=langgraph-human-review-minimal) |
|---|---|---|
| Interface | API only | Next.js web app |
| What gets reviewed | A drafted reply to a message | Data extracted from documents |
| Waiting items | One run at a time by id, kept in memory | Review queue |
| History | None | Document history with old and new values |
| Accounts | None | Sign-up, admin and user roles |

The full kit column comes from its product page. Editions differ.

## FAQ

**Does it need an API key?**
Yes, for a real model: set the key for your provider or plug in your own model through `MODEL_FACTORY`. Without a key the app starts and starting a run returns a clear error.

**Are runs saved after a restart?**
No. Runs are kept in memory and a restart clears them. To keep them you would add a checkpointer that saves to a database.

**Does it send real emails?**
No. An approved text goes to an in-memory outbox. A real email sender can fail halfway or send twice, and needs its own protection.

**Can I use it in a commercial project?**
Yes. It is MIT licensed. Add authentication first: the API has no login and spends your key.

## Learn more

- Guide: [OCR Invoice Extraction With Human Review: A Design Guide](https://www.boilershelf.com/articles/ocr-invoice-extraction-with-human-review-a-design-guide?utm_source=github&utm_medium=readme&utm_campaign=langgraph-human-review-minimal)
- Full application: [Document Workflow Delivery Kit](https://www.boilershelf.com/store/ai-agent-boilerplates/document-workflow-delivery-kit?utm_source=github&utm_medium=readme&utm_campaign=langgraph-human-review-minimal) is paid source code for a complete document processing application.
- All kits: [boilershelf.com](https://www.boilershelf.com/?utm_source=github&utm_medium=readme&utm_campaign=langgraph-human-review-minimal)

## Contributing

Bug reports and small fixes are welcome. Please open an issue before a large change.

## License

MIT. See [LICENSE](LICENSE).
