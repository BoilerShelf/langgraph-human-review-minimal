import asyncio
import logging

import pytest
from langchain_core.messages import AIMessage

from app.routers.dependencies import get_model_builder
from app.services.runs import RunService


async def create(client, message="Where is my parcel?"):
    return (await client.post("/runs", json={"message": message})).json()


async def decide(client, run, action, revision=None, **extra):
    body = {"action": action, "revision": revision or run["revision"], **extra}
    return await client.post(f"/runs/{run['run_id']}/decision", json=body)


async def outbox(client):
    return (await client.get("/outbox")).json()["items"]


async def test_create_waits_for_review(client):
    response = await client.post("/runs", json={"message": "Where is my parcel?"})

    assert response.status_code == 201
    run = response.json()
    assert run["status"] == "waiting_for_review"
    assert run["message"] == "Where is my parcel?"
    assert (run["revision"], run["redrafts_left"], run["draft"]) == (1, 2, "draft 1")
    assert await outbox(client) == []


async def test_approve_sends_the_draft_once(client):
    run = await create(client)

    done = (await decide(client, run, "approve")).json()
    again = await decide(client, run, "approve")

    assert (done["status"], done["final"]) == ("sent", "draft 1")
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "RUN_NOT_WAITING"
    assert [(i["text"], i["edited"]) for i in await outbox(client)] == [("draft 1", False)]


async def test_edit_sends_the_edited_text(client):
    run = await create(client)

    await decide(client, run, "edit", text="My own words.")

    assert [(i["text"], i["edited"]) for i in await outbox(client)] == [("My own words.", True)]


async def test_redraft_gets_the_old_draft_and_all_feedback(client, model):
    run = await create(client)

    run = (await decide(client, run, "reject", feedback="Shorter.")).json()
    run = (await decide(client, run, "reject", feedback="Say 30 days.")).json()

    assert (run["revision"], run["redrafts_left"]) == (3, 0)
    assert run["feedback"] == ["Shorter.", "Say 30 days."]
    for part in ("draft 2", "- Shorter.", "- Say 30 days."):
        assert part in model.seen[-1]


async def test_third_rejection_closes_and_sends_nothing(client, model):
    run = await create(client)
    for _ in range(3):
        run = (await decide(client, run, "reject", feedback="No.")).json()

    assert run["status"] == "closed"
    assert len(model.seen) == 3
    assert await outbox(client) == []


async def test_discard_closes_without_another_model_call(client, model):
    run = await create(client)

    run = (await decide(client, run, "discard")).json()

    assert run["status"] == "closed"
    assert len(model.seen) == 1
    assert await outbox(client) == []


async def test_five_approvals_at_once_send_once(client):
    run = await create(client)

    replies = await asyncio.gather(*[decide(client, run, "approve") for _ in range(5)])

    assert sorted(r.status_code for r in replies) == [200, 409, 409, 409, 409]
    assert len(await outbox(client)) == 1


async def test_old_revision_is_refused(client):
    run = await create(client)
    await decide(client, run, "reject", feedback="Shorter.")

    response = await decide(client, run, "approve", revision=1)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "REVISION_MISMATCH"
    assert await outbox(client) == []


async def test_unknown_run_makes_no_model_call(client, model):
    run = {"run_id": "nope", "revision": 1}

    replies = [
        await client.get("/runs/nope"),
        await decide(client, run, "reject", feedback="x"),
        await client.post("/runs/nope/retry"),
    ]

    assert [r.status_code for r in replies] == [404, 404, 404]
    assert model.seen == []


async def test_two_runs_do_not_mix(client):
    first = await create(client, "First")
    second = await create(client, "Second")

    await decide(client, first, "approve")
    second = (await client.get(f"/runs/{second['run_id']}")).json()

    assert (second["status"], second["message"]) == ("waiting_for_review", "Second")


@pytest.mark.parametrize("gap", ["[order number]", "{name}", "<Your Name>"])
async def test_gaps_block_approve_and_edit(client, model, gap):
    model.script = [f"Dear {gap}, hello."]
    run = await create(client)

    approve = await decide(client, run, "approve")
    edit = await decide(client, run, "edit", text=f"Hi {gap}")

    assert approve.json()["error"]["details"] == {"placeholders": [gap]}
    assert edit.status_code == 409
    assert await outbox(client) == []
    assert (await decide(client, run, "edit", text="Dear Sam, hello.")).status_code == 200


async def test_email_address_is_not_a_gap(client, model):
    model.script = ["Write to <help@example.com>."]
    run = await create(client)

    assert (await decide(client, run, "approve")).status_code == 200


async def test_reply_in_blocks_is_read_as_text(client, model):
    model.script = [AIMessage(content=[{"type": "text", "text": "From a block."}])]

    assert (await create(client))["draft"] == "From a block."


@pytest.mark.parametrize(
    "reply",
    [
        RuntimeError("provider down"),
        "   ",
        AIMessage(content="Half a", response_metadata={"finish_reason": "MAX_TOKENS"}),
        AIMessage(content="Half a", response_metadata={"finish_reason": "length"}),
    ],
)
async def test_unusable_reply_is_a_failure_that_can_be_retried(client, model, reply):
    model.script = [reply]

    failed = await client.post("/runs", json={"message": "Hello"})

    assert failed.status_code == 502
    run_id = failed.json()["error"]["details"]["run_id"]
    run = (await client.get(f"/runs/{run_id}")).json()
    assert (run["status"], run["draft"], run["revision"]) == ("draft_failed", None, 0)
    retried = (await client.post(f"/runs/{run_id}/retry")).json()
    assert retried["status"] == "waiting_for_review"


async def test_slow_model_times_out(client, model, settings, app):
    settings.model_timeout_seconds = 0.01
    app.state.runs = RunService(settings)
    model.delay = 1

    response = await client.post("/runs", json={"message": "Hello"})

    assert response.status_code == 502


async def test_failed_redraft_keeps_the_feedback(client, model):
    run = await create(client)
    model.script = [RuntimeError("provider down")]

    failed = await decide(client, run, "reject", feedback="Shorter.")
    stuck = (await client.get(f"/runs/{run['run_id']}")).json()
    early = await decide(client, run, "approve")
    retried = (await client.post(f"/runs/{run['run_id']}/retry")).json()

    assert failed.status_code == 502
    assert (stuck["status"], stuck["feedback"]) == ("draft_failed", ["Shorter."])
    assert early.status_code == 409
    assert (retried["status"], retried["revision"]) == ("waiting_for_review", 2)
    assert "- Shorter." in model.seen[-1]


async def test_failed_send_can_be_retried(client, app, model, monkeypatch):
    run = await create(client)
    outbox_store = app.state.runs.outbox

    def fail(item):
        raise OSError("disk full")

    monkeypatch.setattr(outbox_store, "send", fail)
    failed = await decide(client, run, "approve")
    stuck = (await client.get(f"/runs/{run['run_id']}")).json()
    monkeypatch.undo()
    retried = (await client.post(f"/runs/{run['run_id']}/retry")).json()

    assert failed.status_code == 502
    assert stuck["status"] == "finishing"
    assert retried["status"] == "sent"
    assert len(await outbox(client)) == 1
    assert len(model.seen) == 1


async def test_retry_of_a_run_that_did_not_fail(client):
    run = await create(client)

    assert (await client.post(f"/runs/{run['run_id']}/retry")).status_code == 409


async def test_status_while_drafting(client, model):
    run = await create(client)
    model.delay = 0.2

    pending = asyncio.create_task(decide(client, run, "reject", feedback="Shorter."))
    await asyncio.sleep(0.05)
    during = (await client.get(f"/runs/{run['run_id']}")).json()
    await pending

    assert during["status"] == "drafting"


@pytest.mark.parametrize(
    "body",
    [
        {"action": "approve"},
        {"action": "send", "revision": 1},
        {"action": "edit", "revision": 1, "text": "  "},
        {"action": "reject", "revision": 1, "feedback": ""},
        {"action": "approve", "revision": 1, "text": "ignored?"},
    ],
)
async def test_bad_decisions_get_422(client, body):
    run = await create(client)

    response = await client.post(f"/runs/{run['run_id']}/decision", json=body)

    assert response.status_code == 422


async def test_no_key_creates_nothing(client, app):
    del app.dependency_overrides[get_model_builder]

    blank = await client.post("/runs", json={"message": "   "})
    response = await client.post("/runs", json={"message": "Hello"})

    assert blank.status_code == 422
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "PROVIDER_KEY_MISSING"
    assert app.state.runs._locks == {}


async def test_no_text_in_the_logs(client, model, caplog):
    caplog.set_level(logging.DEBUG)
    run = await create(client, "SECRET-MESSAGE")
    model.script = [RuntimeError("SECRET-ERROR")]

    await decide(client, run, "reject", feedback="SECRET-FEEDBACK")

    app_lines = [r.getMessage() for r in caplog.records if r.name.startswith("app")]
    assert app_lines
    assert "SECRET" not in caplog.text
