import datetime
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from support import event_seed as seed
from support.http import principal

from core.config.settings import settings
from core.schema.message.notify import NotificationRequest
from core.schema.message.profile import (
    CollectivePendingResponse,
    PendingPersonData,
)

V4 = "/event/v4"
ADMIN = principal(superuser=True)
NOW = datetime.datetime.now(datetime.UTC)


class World:
    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine

    async def setup(self) -> None:
        self.leader = await seed.person(self.engine, "Leader")
        self.anna = await seed.person(self.engine, "Petrova", "Anna")
        self.boris = await seed.person(self.engine, "Ivanov", "Boris")
        self.stranger = await seed.person(self.engine, "Stranger")
        self.choir = await seed.collective(self.engine, "Choir", self.leader)
        self.anna_member = await seed.member(self.engine, self.anna, self.choir)
        self.boris_member = await seed.member(self.engine, self.boris, self.choir)
        self.leader_user = uuid4()
        self.as_leader = principal(person_id=self.leader, user_id=self.leader_user)
        self.as_anna = principal(person_id=self.anna)
        self.as_stranger = principal(person_id=self.stranger)


@pytest.fixture
async def world(event_engine: AsyncEngine) -> World:
    w = World(event_engine)
    await w.setup()
    return w


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[NotificationRequest]:
    sent: list[NotificationRequest] = []

    async def record(request: NotificationRequest) -> None:
        sent.append(request)

    monkeypatch.setattr("event.service.automation.send_notification", record)
    return sent


@pytest.fixture
def owing(monkeypatch: pytest.MonkeyPatch) -> list[PendingPersonData]:
    items: list[PendingPersonData] = []

    async def answer(collective_id: UUID, members: dict[UUID, Any]) -> Any:
        return CollectivePendingResponse(
            has_policy=True, items=[i for i in items if i.person_id in members]
        )

    monkeypatch.setattr("event.service.automation._pending_rpc", answer)
    return items


def _settings(response: httpx.Response) -> dict[str, Any]:
    assert response.status_code == 200, response.text
    return response.json()


async def test_settings_start_from_the_defaults_and_members_read_them(
    api: httpx.AsyncClient, world: World
) -> None:
    url = f"{V4}/collectives/{world.choir}/settings"

    lead = _settings(await api.get(url, headers=world.as_leader))
    member = _settings(await api.get(url, headers=world.as_anna))
    stranger = await api.get(url, headers=world.as_stranger)

    assert lead["can_manage"] is True and lead["revision"] == 0
    assert member["can_manage"] is False
    assert member["settings"] == lead["settings"]
    assert lead["settings"]["member_sort"]["keys"] == ["role", "name"]
    assert lead["settings"]["reminders"]["attendance"]["enabled"] is False
    assert stranger.status_code == 403


async def test_a_patch_changes_only_what_it_names(
    api: httpx.AsyncClient, world: World, event_engine: AsyncEngine
) -> None:
    url = f"{V4}/collectives/{world.choir}/settings"
    body = {"reminders": {"attendance": {"enabled": True, "interval_hours": 12}}}

    saved = _settings(await api.patch(url, json=body, headers=world.as_leader))
    again = _settings(await api.patch(url, json=body, headers=world.as_leader))
    by_member = await api.patch(url, json=body, headers=world.as_anna)

    rule = saved["settings"]["reminders"]["attendance"]
    assert rule == {"enabled": True, "interval_hours": 12, "after_hours": 2}
    assert saved["settings"]["reminders"]["consent"]["enabled"] is False
    assert saved["revision"] == 1 and again["revision"] == 1
    assert by_member.status_code == 403
    async with event_engine.begin() as conn:
        due = (
            await conn.execute(
                text(
                    "SELECT reminders_due_at FROM collective_settings "
                    "WHERE collective_id = :c"
                ),
                {"c": world.choir},
            )
        ).scalar_one()
    assert due is not None


async def test_a_rule_that_goes_nowhere_is_refused(
    api: httpx.AsyncClient, world: World
) -> None:
    url = f"{V4}/collectives/{world.choir}/settings"
    body = {"status_rules": [{"from_status": "planned", "to_status": "planned"}]}

    response = await api.patch(url, json=body, headers=world.as_leader)

    assert response.status_code == 422
    assert response.json()["detail"] == "COLLECTIVE_SETTINGS_INVALID"


async def test_presets_are_public_limited_for_leaders_and_applied_as_a_patch(
    api: httpx.AsyncClient, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "COLLECTIVE_PRESETS_PER_USER", 1)
    body = {
        "title": "By roles and joining",
        "author_label": "Choir leader",
        "data": {"member_sort": {"keys": ["role", "joined_at"]}},
    }

    created = await api.post(f"{V4}/presets", json=body, headers=world.as_leader)
    second = await api.post(f"{V4}/presets", json=body, headers=world.as_leader)
    by_member = await api.post(f"{V4}/presets", json=body, headers=world.as_anna)
    official = await api.post(
        f"{V4}/presets", json={**body, "title": "Official"}, headers=ADMIN
    )
    listed = await api.get(f"{V4}/presets", headers=world.as_leader)

    assert created.status_code == 201, created.text
    assert created.json()["is_mine"] is True and created.json()["is_official"] is False
    assert second.status_code == 409
    assert by_member.status_code == 403
    assert official.status_code == 201 and official.json()["is_official"] is True
    titles = [item["title"] for item in listed.json()["items"]]
    assert titles == ["By roles and joining", "Official"]

    url = f"{V4}/collectives/{world.choir}/settings"
    await api.patch(
        url,
        json={"reminders": {"consent": {"enabled": True}}},
        headers=world.as_leader,
    )
    applied = _settings(
        await api.post(
            f"{url}/apply-preset/{created.json()['id']}", headers=world.as_leader
        )
    )
    assert applied["settings"]["member_sort"]["keys"] == ["role", "joined_at"]
    assert applied["settings"]["reminders"]["consent"]["enabled"] is True

    preset = f"{V4}/presets/{created.json()['id']}"
    foreign = await api.patch(preset, json={"title": "x"}, headers=world.as_anna)
    assert foreign.status_code == 403
    assert (await api.delete(preset, headers=world.as_leader)).status_code == 204


async def test_the_bell_reminds_each_unmarked_member_once_per_cooldown(
    api: httpx.AsyncClient,
    world: World,
    sent: list[NotificationRequest],
    owing: list[PendingPersonData],
) -> None:
    concert = await seed.event(world.engine, "Concert", seed.day(-1), [world.choir])
    await seed.attendance(world.engine, concert.of(world.choir), world.anna_member)
    await seed.attendance(
        world.engine, concert.of(world.choir), world.boris_member, marked=True
    )
    owing.append(
        PendingPersonData(person_id=world.boris, needs_consent=True, missing_fields=0)
    )
    base = f"{V4}/collectives/{world.choir}/reminders"

    pending = await api.get(
        f"{base}/pending", params={"event_id": str(concert.id)}, headers=world.as_leader
    )
    rung = await api.post(
        base,
        json={"kind": "attendance", "event_id": str(concert.id)},
        headers=world.as_leader,
    )
    again = await api.post(
        base,
        json={"kind": "attendance", "event_id": str(concert.id)},
        headers=world.as_leader,
    )
    consent = await api.post(base, json={"kind": "consent"}, headers=world.as_leader)
    by_member = await api.get(f"{base}/pending", headers=world.as_anna)

    assert pending.status_code == 200, pending.text
    assert pending.json()["attendance"] == 1 and pending.json()["consent"] == 1
    assert rung.json() == {"sent": 1}
    assert again.status_code == 429 and int(again.headers["Retry-After"]) > 0
    assert consent.json() == {"sent": 1}
    assert by_member.status_code == 403
    assert [r.person_ids for r in sent] == [[world.anna], [world.boris]]
    assert all(r.type == "collective.reminder" for r in sent)


async def test_scheduled_reminders_respect_the_interval(
    api: httpx.AsyncClient,
    world: World,
    sent: list[NotificationRequest],
    event_sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    from event.service.automation import ReminderService
    from event.uow.settings import AutomationUOW

    concert = await seed.event(world.engine, "Concert", seed.day(-1), [world.choir])
    await seed.stage(
        world.engine,
        concert.id,
        NOW - datetime.timedelta(hours=5),
        NOW - datetime.timedelta(hours=3),
    )
    await seed.attendance(world.engine, concert.of(world.choir), world.anna_member)
    await api.patch(
        f"{V4}/collectives/{world.choir}/settings",
        json={"reminders": {"attendance": {"enabled": True, "after_hours": 1}}},
        headers=world.as_leader,
    )
    service = ReminderService(AutomationUOW(event_sessionmaker))

    first = await service.run_due(datetime.datetime.now(datetime.UTC))
    later = datetime.datetime.now(datetime.UTC) + datetime.timedelta(hours=2)
    second = await service.run_due(later)

    assert first == 1 and second == 1
    assert [r.person_ids for r in sent] == [[world.anna]]


async def test_a_status_rule_moves_an_event_once(
    api: httpx.AsyncClient,
    world: World,
    notices: list[UUID],
    event_sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    from event.service.automation import StatusAutomationService
    from event.uow.settings import AutoStatusUOW

    other = await seed.collective(world.engine, "Orchestra", world.stranger)
    staged = await seed.event(
        world.engine, "Staged", seed.day(0), [world.choir], status="planned"
    )
    await seed.stage(world.engine, staged.id, NOW - datetime.timedelta(minutes=30))
    dated = await seed.event(
        world.engine, "Dated", seed.day(-1), [world.choir], status="planned"
    )
    future = await seed.event(
        world.engine, "Future", seed.day(5), [world.choir], status="planned"
    )
    foreign = await seed.event(
        world.engine, "Foreign", seed.day(-1), [other, world.choir], status="planned"
    )
    async with world.engine.begin() as conn:
        await conn.execute(
            text("UPDATE event SET organizer_id = :o WHERE id = :id"),
            {"o": other, "id": foreign.id},
        )
    await api.patch(
        f"{V4}/collectives/{world.choir}/settings",
        json={"status_rules": [{"from_status": "planned", "to_status": "active"}]},
        headers=world.as_leader,
    )
    service = StatusAutomationService(AutoStatusUOW(event_sessionmaker))

    moved = await service.run_due(datetime.datetime.now(datetime.UTC))
    await _back_to_planned(world.engine, staged.id)
    later = datetime.datetime.now(datetime.UTC) + datetime.timedelta(minutes=5)
    again = await service.run_due(later)

    assert moved == 2 and again == 0
    assert set(notices) == {staged.id, dated.id}
    assert await _status(world.engine, dated.id) == "active"
    assert await _status(world.engine, future.id) == "planned"
    assert await _status(world.engine, foreign.id) == "planned"


async def _status(engine: AsyncEngine, event_id: UUID) -> str:
    async with engine.begin() as conn:
        return (
            await conn.execute(
                text(
                    "SELECT s.name FROM event e JOIN event_status s "
                    "ON s.id = e.status_id WHERE e.id = :id"
                ),
                {"id": event_id},
            )
        ).scalar_one()


async def _back_to_planned(engine: AsyncEngine, event_id: UUID) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE event SET status_id = "
                "(SELECT id FROM event_status WHERE name = 'planned') WHERE id = :id"
            ),
            {"id": event_id},
        )


async def test_the_roster_says_when_each_member_joined(
    api: httpx.AsyncClient, world: World
) -> None:
    url = f"{V4}/collectives/{world.choir}/roster"

    roster = await api.get(url, headers=world.as_anna)
    stranger = await api.get(url, headers=world.as_stranger)

    assert roster.status_code == 200, roster.text
    members = roster.json()["members"]
    assert {m["person"]["id"] for m in members} == {str(world.anna), str(world.boris)}
    assert all(m["joined_at"] for m in members)
    assert stranger.status_code == 403
