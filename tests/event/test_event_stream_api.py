import asyncio
from uuid import uuid4

import httpx
import pytest
from support.http import principal

from core.config.settings import settings
from core.utils.live import LiveEvent, LiveHub, LiveTopic, StreamOwner, hub

V3 = "/event/v3"


@pytest.fixture
async def api() -> httpx.AsyncClient:
    from event.app.app import app

    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://test"
    )


async def test_a_ticket_needs_a_person_and_opens_one_stream_once(
    api: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "LIVE_STREAM_MAX_SECONDS", 0.05)
    person = uuid4()
    no_person = await api.post(f"{V3}/me/stream/ticket", headers=principal())
    issued = await api.post(
        f"{V3}/me/stream/ticket", headers=principal(person_id=person)
    )
    ticket = issued.json()["ticket"]

    first = await api.get(f"{V3}/me/stream", params={"ticket": ticket})
    second = await api.get(f"{V3}/me/stream", params={"ticket": ticket})
    forged = await api.get(f"{V3}/me/stream", params={"ticket": "nope"})

    assert no_person.status_code == 403
    assert issued.json()["expires_in"] == settings.LIVE_TICKET_TTL_SECONDS
    assert first.status_code == 200
    assert first.headers["content-type"].startswith("text/event-stream")
    assert first.headers["x-accel-buffering"] == "no"
    assert second.status_code == forged.status_code == 401
    assert second.json()["detail"] == "LIVE_TICKET_INVALID"


async def test_a_stream_says_what_changed_and_keeps_the_line_alive(
    api: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "LIVE_STREAM_MAX_SECONDS", 0.6)
    monkeypatch.setattr(settings, "LIVE_HEARTBEAT_SECONDS", 0.2)
    person = uuid4()
    ticket = await hub.issue_ticket(StreamOwner(uuid4(), person))

    reading = asyncio.create_task(api.get(f"{V3}/me/stream", params={"ticket": ticket}))
    for _ in range(500):
        if hub.open_streams(person):
            break
        await asyncio.sleep(0.01)
    await hub.publish([person], LiveEvent(LiveTopic.ONBOARDING, "o-1", deleted=True))
    await hub.publish([uuid4()], LiveEvent(LiveTopic.TODO))
    response = await reading

    body = response.text
    assert body.startswith("retry: 5000\n\nevent: ready\ndata: {}\n\n")
    assert (
        'event: changed\ndata: {"topic": "onboarding", "id": "o-1", "deleted": true}'
        in body
    )
    assert '"topic": "todo"' not in body
    assert ": ping\n\n" in body
    assert hub.open_streams(person) == 0


async def test_the_oldest_stream_of_a_person_gives_way(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "LIVE_STREAMS_PER_PERSON", 1)
    local = LiveHub()
    person = uuid4()

    async with local.subscribe(person) as first, local.subscribe(person) as second:
        await local.publish([person], LiveEvent(LiveTopic.TODO))
        assert first.get_nowait() is None
        assert second.get_nowait() == LiveEvent(LiveTopic.TODO)
        assert local.open_streams(person) == 1


async def test_closing_the_hub_ends_every_stream() -> None:
    local = LiveHub()
    person = uuid4()

    async with local.subscribe(person) as queue:
        await local.close()
        assert queue.get_nowait() is None
