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
    assert created.json()["author_person_id"] == str(world.leader)

    async def titles_of(**params: Any) -> list[str]:
        page = await api.get(f"{V4}/presets", params=params, headers=world.as_leader)
        return [item["title"] for item in page.json()["items"]]

    assert await titles_of(mine="true") == ["By roles and joining"]
    assert await titles_of(official="true") == ["Official"]
    both = ["By roles and joining", "Official"]
    assert await titles_of(section="member_sort") == both
    assert await titles_of(section="reminders") == []
    assert await titles_of(search="offic") == ["Official"]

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


async def _walk(
    api: httpx.AsyncClient, url: str, headers: dict[str, str], **params: Any
) -> list[tuple[str, str | None]]:
    rows: list[tuple[str, str | None]] = []
    cursor: str | None = None
    while True:
        query = {**params, **({"cursor": cursor} if cursor else {})}
        page = await api.get(url, params=query, headers=headers)
        assert page.status_code == 200, page.text
        body = page.json()
        rows += [(r["member"]["person"]["surname"], r["role_id"]) for r in body["rows"]]
        cursor = body["next_cursor"]
        if cursor is None:
            return rows


async def test_the_roster_is_sorted_and_paged_on_the_server(
    api: httpx.AsyncClient, world: World
) -> None:
    carl = await seed.person(world.engine, "Sidorov", "Carl")
    dina = await seed.person(world.engine, "Antonova", "Dina")
    await seed.member(world.engine, carl, world.choir)
    await seed.member(world.engine, dina, world.choir, active=False)
    solo = await seed.role(world.engine, world.choir, "Solo", [world.anna_member])
    bass = await seed.role(
        world.engine, world.choir, "Bass", [world.anna_member, world.boris_member]
    )
    settings_url = f"{V4}/collectives/{world.choir}/settings"
    url = f"{V4}/collectives/{world.choir}/roster"
    sort = {"role_order": [str(solo), str(bass)], "duplicates": "each"}
    patched = await api.patch(
        settings_url, json={"member_sort": sort}, headers=world.as_leader
    )
    assert patched.status_code == 200, patched.text

    each = await _walk(api, url, world.as_anna, limit=2)
    first = await api.get(url, params={"limit": 2}, headers=world.as_anna)
    await api.patch(
        settings_url,
        json={"member_sort": {"duplicates": "first", "without_role": "hidden"}},
        headers=world.as_leader,
    )
    stale = await api.get(
        url, params={"cursor": first.json()["next_cursor"]}, headers=world.as_anna
    )
    hidden = await _walk(api, url, world.as_anna, limit=1)
    only = await _walk(api, url, world.as_anna, member_id=str(world.boris_member))
    found = await _walk(api, url, world.as_anna, search="petro")
    by_role = await _walk(api, url, world.as_anna, search="sol")
    stranger = await api.get(url, headers=world.as_stranger)

    assert each == [
        ("Petrova", str(solo)),
        ("Ivanov", str(bass)),
        ("Petrova", str(bass)),
        ("Sidorov", None),
        ("Antonova", None),
    ]
    assert stale.status_code == 422
    assert stale.json()["detail"] == "ROSTER_CURSOR_INVALID"
    assert hidden == [("Petrova", str(solo)), ("Ivanov", str(bass))]
    assert only == [("Ivanov", str(bass))]
    assert found == [("Petrova", str(solo))]
    assert by_role == [("Petrova", str(solo))]
    assert stranger.status_code == 403


async def test_the_join_date_is_the_first_one_unless_the_collective_resets_it(
    api: httpx.AsyncClient, world: World
) -> None:
    first = datetime.datetime(2025, 1, 1, tzinfo=datetime.UTC)
    back = datetime.datetime(2026, 6, 1, tzinfo=datetime.UTC)
    async with world.engine.begin() as conn:
        await conn.execute(text("SET LOCAL session_replication_role = replica"))
        await conn.execute(
            text("UPDATE member SET created_at = :c, activated_at = :c WHERE id = :m"),
            {"c": first + datetime.timedelta(days=30), "m": world.anna_member},
        )
        await conn.execute(
            text("UPDATE member SET created_at = :c, activated_at = :a WHERE id = :m"),
            {"c": first, "a": back, "m": world.boris_member},
        )
    settings_url = f"{V4}/collectives/{world.choir}/settings"
    url = f"{V4}/collectives/{world.choir}/roster"
    by_joining = {"member_sort": {"keys": ["joined_at"]}}
    await api.patch(settings_url, json=by_joining, headers=world.as_leader)

    kept = await api.get(url, headers=world.as_anna)
    await api.patch(
        settings_url,
        json={"member_sort": {"reset_on_return": True}},
        headers=world.as_leader,
    )
    reset = await api.get(url, headers=world.as_anna)

    def order(page: httpx.Response) -> list[tuple[str, str]]:
        return [
            (r["member"]["person"]["surname"], r["member"]["joined_at"][:10])
            for r in page.json()["rows"]
        ]

    assert order(kept) == [("Ivanov", "2025-01-01"), ("Petrova", "2025-01-31")]
    assert order(reset) == [("Petrova", "2025-01-31"), ("Ivanov", "2026-06-01")]


async def test_the_defaults_automate_nothing_and_the_catalog_names_the_conditions(
    api: httpx.AsyncClient, world: World
) -> None:
    from event.dto.collective_settings import StatusCondition, defaults, parse

    settings_of_new = parse(defaults())
    catalog = await api.get(f"{V4}/settings-catalog", headers=world.as_anna)

    assert not any(rule.enabled for _, rule in settings_of_new.reminders.items())
    assert settings_of_new.status_rules == []
    assert catalog.status_code == 200, catalog.text
    assert {c["key"] for c in catalog.json()["conditions"]} == {
        c.value for c in StatusCondition
    }
    defaults = catalog.json()["defaults"]
    assert defaults["status_rules"] == []
    assert not any(r["enabled"] for r in defaults["reminders"].values())
    assert defaults["member_sort"]["keys"]


async def test_every_saved_change_is_in_the_history_with_its_author(
    api: httpx.AsyncClient, world: World
) -> None:
    url = f"{V4}/collectives/{world.choir}/settings"
    consent = {"reminders": {"consent": {"enabled": True}}}
    await api.patch(url, json=consent, headers=world.as_leader)
    await api.patch(url, json=consent, headers=world.as_leader)
    preset = await api.post(
        f"{V4}/presets",
        json={"title": "Roles first", "data": {"member_sort": {"keys": ["role"]}}},
        headers=ADMIN,
    )
    await api.post(f"{url}/apply-preset/{preset.json()['id']}", headers=ADMIN)

    first = await api.get(f"{url}/history", params={"limit": 1}, headers=ADMIN)
    rest = await api.get(
        f"{url}/history",
        params={"limit": 1, "before": first.json()["next_cursor"]},
        headers=world.as_leader,
    )
    by_member = await api.get(f"{url}/history", headers=world.as_anna)

    assert first.status_code == 200, first.text
    newest = first.json()["items"]
    assert [c["revision"] for c in newest] == [2]
    assert newest[0]["by_superuser"] is True
    assert newest[0]["preset_title"] == "Roles first"
    assert newest[0]["before"]["member_sort"]["keys"] != ["role"]
    assert newest[0]["after"]["member_sort"]["keys"] == ["role"]
    older = rest.json()
    assert [c["revision"] for c in older["items"]] == [1]
    assert older["next_cursor"] is None
    change = older["items"][0]
    assert change["author_person_id"] == str(world.leader)
    assert change["by_superuser"] is False and change["preset_id"] is None
    assert change["before"]["reminders"]["consent"]["enabled"] is False
    assert change["after"]["reminders"]["consent"]["enabled"] is True
    assert by_member.status_code == 403


async def test_only_the_administration_marks_a_preset_official_or_drops_any(
    api: httpx.AsyncClient, world: World
) -> None:
    body = {"title": "Roles", "data": {"member_sort": {"keys": ["role"]}}}
    created = await api.post(f"{V4}/presets", json=body, headers=world.as_leader)
    preset = f"{V4}/presets/{created.json()['id']}"

    by_leader = await api.patch(
        preset, json={"is_official": True}, headers=world.as_leader
    )
    by_admin = await api.patch(preset, json={"is_official": True}, headers=ADMIN)
    unmarked = await api.patch(preset, json={"is_official": False}, headers=ADMIN)
    dropped = await api.delete(preset, headers=ADMIN)

    assert by_leader.status_code == 403
    assert by_leader.json()["detail"] == "PRESET_OFFICIAL_ADMIN_ONLY"
    assert by_admin.status_code == 200 and by_admin.json()["is_official"] is True
    assert by_admin.json()["author_person_id"] == str(world.leader)
    assert unmarked.json()["is_official"] is False
    assert dropped.status_code == 204
    assert (await api.get(preset, headers=world.as_leader)).status_code == 404
