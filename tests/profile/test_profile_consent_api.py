from dataclasses import dataclass
from datetime import timedelta
from hashlib import sha256
from profile.service.collective_policy import CollectivePolicyService
from profile.service.organization import OrganizationService
from profile.uow.consent import ConsentUOW
from profile.uow.organization import OrganizationUOW
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from support.event import JOINED_LONG_AGO, FakeEvent
from support.http import AsPerson, principal

from core.config.settings import settings
from core.schema.message.org import OrganizationData

V1 = "/profile/v1"
V2 = "/profile/v2"
V3 = "/profile/v3"
ADMIN = principal(superuser=True)
PHONE = "+7 900 000-00-00"
NUMBER = "4510 246813"


@dataclass
class World:
    collective: UUID
    leader: UUID
    alice: UUID
    bob: UUID
    leader_h: dict[str, str]
    alice_h: dict[str, str]
    bob_h: dict[str, str]
    outsider_h: dict[str, str]


async def _person(api: httpx.AsyncClient, surname: str) -> UUID:
    created = await api.post(
        f"{V1}/persons", json={"surname": surname, "name": "Ivan"}, headers=ADMIN
    )
    person_id = UUID(created.json()["id"])
    profile = await api.post(
        f"{V1}/profiles", json={"id": str(person_id)}, headers=ADMIN
    )
    assert profile.status_code == 200, profile.text
    return person_id


async def _sql(engine: AsyncEngine, sql: str, **params: Any) -> list[Any]:
    async with engine.begin() as conn:
        result = await conn.execute(text(sql), params)
        return list(result.all()) if result.returns_rows else []


@pytest.fixture
async def world(
    api: httpx.AsyncClient, as_person: AsPerson, event: FakeEvent
) -> World:
    leader = await _person(api, "Leader")
    alice = await _person(api, "Alice")
    bob = await _person(api, "Bob")
    outsider = await _person(api, "Stranger")
    collective = uuid4()
    event.collective(collective, leader, {leader, alice, bob}, name="Ансамбль")
    return World(
        collective=collective,
        leader=leader,
        alice=alice,
        bob=bob,
        leader_h=await as_person(leader),
        alice_h=await as_person(alice),
        bob_h=await as_person(bob),
        outsider_h=await as_person(outsider),
    )


def _url(world: World, tail: str) -> str:
    return f"{V3}/collectives/{world.collective}/{tail}"


async def _publish(
    api: httpx.AsyncClient,
    world: World,
    fields: list[str],
    headers: dict[str, str] | None = None,
    **body: Any,
) -> httpx.Response:
    return await api.post(
        _url(world, "policies"),
        json={"fields": fields, **body},
        headers=world.leader_h if headers is None else headers,
    )


async def _published(
    api: httpx.AsyncClient, world: World, fields: list[str], **body: Any
) -> dict[str, Any]:
    response = await _publish(api, world, fields, **body)
    assert response.status_code == 201, response.text
    return response.json()


def _hash(policy: dict[str, Any]) -> str:
    return sha256(policy["text"].encode()).hexdigest()


async def _consent(
    api: httpx.AsyncClient,
    world: World,
    headers: dict[str, str],
    policy: dict[str, Any],
    digest: str | None = None,
) -> httpx.Response:
    return await api.post(
        _url(world, "consent"),
        json={"policy_id": policy["id"], "text_hash": digest or _hash(policy)},
        headers={**headers, "User-Agent": "pytest-browser/1.0"},
    )


async def _agreed(
    api: httpx.AsyncClient,
    world: World,
    headers: dict[str, str],
    policy: dict[str, Any],
) -> dict[str, Any]:
    response = await _consent(api, world, headers, policy)
    assert response.status_code == 200, response.text
    return response.json()


async def _reveal(
    api: httpx.AsyncClient,
    world: World,
    subject: UUID,
    key: str,
    headers: dict[str, str] | None = None,
) -> httpx.Response:
    return await api.post(
        _url(world, f"members/{subject}/data/{key}"),
        headers=world.leader_h if headers is None else headers,
    )


async def _export(
    api: httpx.AsyncClient, world: World, headers: dict[str, str] | None = None
) -> httpx.Response:
    return await api.post(
        _url(world, "policy-export"),
        headers=world.leader_h if headers is None else headers,
    )


async def _fill(
    api: httpx.AsyncClient, headers: dict[str, str], *, passport: bool = True
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "surname": "Alice",
        "name": "Ivan",
        "contacts": [{"type": "phone", "value": PHONE}],
        "passports": [
            {
                "number": NUMBER,
                "expire_date": "2031-02-03",
                "issued_date": "2021-02-03",
                "issued_authority": "ОВД Центрального района",
                "name_variant": {"surname": "Ivanova", "name": "Anna"},
            }
        ]
        if passport
        else [],
    }
    response = await api.put(f"{V3}/profiles/my", json=body, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


async def _notices(engine: AsyncEngine, person_id: UUID) -> list[Any]:
    return await _sql(
        engine,
        "SELECT title, body, data FROM notification_outbox "
        "WHERE person_id = :p ORDER BY created_at",
        p=person_id,
    )


async def _journal(engine: AsyncEngine, collective_policies: list[str]) -> list[Any]:
    return await _sql(
        engine,
        "SELECT action, via, subject_person_id, policy_id, fields, outcome, "
        "notified "
        "FROM sensitive_access_log WHERE policy_id = ANY(:p) "
        "ORDER BY created_at, action, subject_person_id NULLS FIRST",
        p=[UUID(p) for p in collective_policies],
    )


async def test_a_leader_publishes_versions_and_the_members_are_told(
    api: httpx.AsyncClient, world: World, profile_engine: AsyncEngine
) -> None:
    first = await _published(api, world, ["passport.number", "contact.phone"])
    same = await _publish(api, world, ["contact.phone", "passport.number"])
    second = await _published(
        api, world, ["contact.phone"], comment="Только телефон, паспорт не нужен"
    )
    [(title, body, data)] = (await _notices(profile_engine, world.alice))[:1]

    assert first["version"] == 1
    assert first["collective_name"] == "Ансамбль"
    assert [field["key"] for field in first["fields"]] == [
        "contact.phone",
        "passport.number",
    ]
    assert "«Ансамбль»" in first["text"] and "версия 1" in first["text"]
    assert "Телефон, Номер паспорта" in first["text"]
    assert "Цель" not in first["text"] and "Комментарий" not in first["text"]
    assert "purpose" not in first and first["comment"] is None
    assert first["text_hash"] == _hash(first)
    assert same.status_code == 409
    assert same.json()["detail"] == "POLICY_UNCHANGED"
    assert second["version"] == 2
    assert "Только телефон" in second["text"]
    assert second["comment"] == "Только телефон, паспорт не нужен"
    assert title == "Политика доступа к данным коллектива"
    assert "опубликовал" in body and "Номер паспорта" in body
    assert "Цель" not in body
    assert data["kind"] == "collective_policy"
    assert data["policy_id"] == first["id"]
    assert len(await _notices(profile_engine, world.bob)) == 2
    assert await _notices(profile_engine, world.leader) == []


async def test_only_the_leader_of_a_confirmed_collective_publishes(
    api: httpx.AsyncClient, world: World, event: FakeEvent
) -> None:
    by_member = await _publish(api, world, ["contact.phone"], headers=world.alice_h)
    not_grantable = await _publish(api, world, ["profile.workplace"])
    long = await _publish(api, world, ["contact.phone"], comment="а" * 501)
    event.unverified.add(world.collective)
    unverified = await _publish(api, world, ["contact.phone"])

    assert (by_member.status_code, by_member.json()["detail"]) == (
        403,
        "NOT_COLLECTIVE_PRINCIPAL",
    )
    assert not_grantable.json()["detail"] == "ACCESS_FIELD_NOT_GRANTABLE"
    assert long.json()["detail"] == "ACCESS_COMMENT_LENGTH"
    assert (unverified.status_code, unverified.json()["detail"]) == (
        403,
        "COLLECTIVE_NOT_VERIFIED",
    )


async def test_the_versions_are_read_by_the_members_and_the_leader(
    api: httpx.AsyncClient, world: World
) -> None:
    await _published(api, world, ["contact.phone"])
    await _published(api, world, ["contact.phone", "passport.number"])

    by_member = await api.get(_url(world, "policies"), headers=world.alice_h)
    by_leader = await api.get(_url(world, "policies"), headers=world.leader_h)
    by_admin = await api.get(_url(world, "policies"), headers=ADMIN)
    by_outsider = await api.get(_url(world, "policies"), headers=world.outsider_h)

    assert [p["version"] for p in by_member.json()] == [2, 1]
    assert by_leader.json() == by_member.json() == by_admin.json()
    assert by_outsider.status_code == 403
    assert by_outsider.json()["detail"] == "NOT_COLLECTIVE_PRINCIPAL"


async def test_a_member_agrees_to_the_text_that_was_shown(
    api: httpx.AsyncClient, world: World, profile_engine: AsyncEngine
) -> None:
    policy = await _published(api, world, ["contact.phone", "passport.number"])
    before = await api.get(_url(world, "consent"), headers=world.alice_h)
    forged = await _consent(api, world, world.alice_h, policy, "0" * 64)
    agreed = await _agreed(api, world, world.alice_h, policy)
    again = await _agreed(api, world, world.alice_h, policy)
    rows = await _sql(
        profile_engine,
        "SELECT action, policy_id, text_hash, user_agent, actor_user_id "
        "FROM policy_consent WHERE subject_person_id = :p",
        p=world.alice,
    )
    outsider = await api.get(_url(world, "consent"), headers=world.outsider_h)

    assert before.json()["state"] == "consent_missing"
    assert [f["key"] for f in before.json()["empty_fields"]] == [
        "contact.phone",
        "passport.number",
    ]
    assert (forged.status_code, forged.json()["detail"]) == (
        422,
        "POLICY_TEXT_MISMATCH",
    )
    assert agreed["state"] == again["state"] == "current"
    assert agreed["consented_versions"] == [1]
    assert len(rows) == 1
    [(action, policy_id, digest, agent, _)] = rows
    assert (action, str(policy_id), digest, agent) == (
        "given",
        policy["id"],
        _hash(policy),
        "pytest-browser/1.0",
    )
    assert (outsider.status_code, outsider.json()["detail"]) == (
        403,
        "NOT_COLLECTIVE_MEMBER",
    )


async def test_an_older_version_cannot_be_agreed_to(
    api: httpx.AsyncClient, world: World
) -> None:
    first = await _published(api, world, ["contact.phone"])
    await _published(api, world, ["contact.phone", "passport.number"])

    response = await _consent(api, world, world.alice_h, first)

    assert (response.status_code, response.json()["detail"]) == (
        409,
        "POLICY_OUTDATED",
    )


async def test_the_leader_opens_one_field_at_a_time_by_consent(
    api: httpx.AsyncClient, world: World, profile_engine: AsyncEngine
) -> None:
    policy = await _published(api, world, ["contact.phone", "passport.number"])
    await _fill(api, world.alice_h)
    await _agreed(api, world, world.alice_h, policy)
    told_before = len(await _notices(profile_engine, world.alice))

    view = await api.get(
        _url(world, f"members/{world.alice}/data"), headers=world.leader_h
    )
    phone = await _reveal(api, world, world.alice, "contact.phone")
    number = await _reveal(api, world, world.alice, "passport.number")
    not_in_policy = await _reveal(api, world, world.alice, "profile.birthdate")
    bobs = await _reveal(api, world, world.bob, "contact.phone")
    by_member = await _reveal(
        api, world, world.alice, "contact.phone", headers=world.bob_h
    )
    journal = await _journal(profile_engine, [policy["id"]])
    told = (await _notices(profile_engine, world.alice))[told_before:]

    assert view.status_code == 200, view.text
    assert view.json()["state"] == "current"
    assert {f["key"]: f["available"] for f in view.json()["fields"]} == {
        "contact.phone": True,
        "passport.number": True,
    }
    assert phone.status_code == 200, phone.text
    assert phone.json()["values"] == [PHONE]
    assert phone.json()["policy_version"] == 1
    assert phone.headers["cache-control"] == "no-store"
    assert number.json()["values"] == [NUMBER]
    assert not_in_policy.json()["detail"] == "ACCESS_FIELD_NOT_REQUESTED"
    assert (bobs.status_code, bobs.json()["detail"]) == (403, "CONSENT_MISSING")
    assert by_member.json()["detail"] == "NOT_COLLECTIVE_PRINCIPAL"
    reads = [row for row in journal if row.action == "read"]
    assert [(r.subject_person_id, r.via, r.fields) for r in reads] == [
        (world.alice, "consent", ["contact.phone"]),
        (world.alice, "consent", ["passport.number"]),
    ]
    assert [r.notified for r in reads] == [True, False]
    denied = {(r.subject_person_id, r.outcome) for r in journal if r.action == "denied"}
    assert denied == {
        (world.bob, "CONSENT_MISSING"),
        (world.alice, "NOT_PRINCIPAL"),
    }
    [(title, body, data)] = told
    assert title == "Просмотр ваших данных"
    assert "Телефон" in body and "руководитель коллектива «Ансамбль»" in body
    assert PHONE not in body
    assert data["kind"] == "consent_read"


async def test_a_newer_version_does_not_cover_its_new_fields(
    api: httpx.AsyncClient, world: World
) -> None:
    first = await _published(api, world, ["contact.phone"])
    await _fill(api, world.alice_h)
    await _agreed(api, world, world.alice_h, first)
    await _published(api, world, ["contact.phone", "passport.number"])

    state = await api.get(_url(world, "consent"), headers=world.alice_h)
    phone = await _reveal(api, world, world.alice, "contact.phone")
    number = await _reveal(api, world, world.alice, "passport.number")
    exported = await _export(api, world)

    assert state.json()["state"] == "consent_outdated"
    assert state.json()["consented_versions"] == [1]
    assert phone.json()["values"] == [PHONE]
    assert phone.json()["policy_version"] == 1
    assert number.json()["detail"] == "CONSENT_MISSING"
    assert exported.status_code == 200, exported.text
    body = exported.json()
    assert body["version"] == 2
    assert [f["key"] for f in body["fields"]] == ["contact.phone", "passport.number"]
    subjects = {UUID(s["person_id"]): s for s in body["subjects"]}
    assert set(subjects) == {world.alice, world.bob}
    alice = subjects[world.alice]
    assert alice["records"] == [{"contact.phone": PHONE}]
    assert (alice["reason"], alice["missing_fields"]) == (
        "consent_outdated",
        ["passport.number"],
    )
    bob = subjects[world.bob]
    assert (bob["records"], bob["reason"]) == ([], "consent_missing")


async def test_a_revocation_closes_every_version_at_once(
    api: httpx.AsyncClient, world: World, event: FakeEvent
) -> None:
    first = await _published(api, world, ["contact.phone"])
    await _fill(api, world.alice_h)
    await _agreed(api, world, world.alice_h, first)
    second = await _published(api, world, ["contact.phone", "passport.number"])
    await _agreed(api, world, world.alice_h, second)
    event.down = True
    revoked = await api.post(_url(world, "consent/revoke"), headers=world.alice_h)
    twice = await api.post(_url(world, "consent/revoke"), headers=world.alice_h)
    event.down = False

    phone = await _reveal(api, world, world.alice, "contact.phone")
    exported = await _export(api, world)
    mine = await api.get(f"{V3}/consents/my", headers=world.alice_h)
    again = await _agreed(api, world, world.alice_h, second)
    reopened = await _reveal(api, world, world.alice, "contact.phone")

    assert revoked.status_code == 200, revoked.text
    assert revoked.json()["state"] == "consent_missing"
    assert revoked.json()["consented_versions"] == []
    assert (twice.status_code, twice.json()["detail"]) == (409, "CONSENT_NOT_GIVEN")
    assert phone.json()["detail"] == "CONSENT_MISSING"
    [alice] = [
        s for s in exported.json()["subjects"] if s["person_id"] == str(world.alice)
    ]
    assert (alice["records"], alice["reason"]) == ([], "consent_missing")
    [item] = mine.json()
    assert (item["collective_name"], item["version"], item["is_revoked"]) == (
        "Ансамбль",
        2,
        True,
    )
    assert again["consented_versions"] == [2]
    assert reopened.json()["values"] == [PHONE]


async def test_a_member_who_came_back_agrees_again(
    api: httpx.AsyncClient,
    world: World,
    event: FakeEvent,
    profile_engine: AsyncEngine,
    profile_sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    policy = await _published(api, world, ["contact.phone"])
    await _fill(api, world.alice_h)
    await _agreed(api, world, world.alice_h, policy)
    event.leave(world.collective, world.alice)
    gone = await _reveal(api, world, world.alice, "contact.phone")
    [(given_at,)] = await _sql(
        profile_engine,
        "SELECT created_at FROM policy_consent WHERE subject_person_id = :p",
        p=world.alice,
    )
    returned_at = given_at + timedelta(microseconds=1)
    event.rejoin(world.collective, world.alice, returned_at)

    state = await api.get(_url(world, "consent"), headers=world.alice_h)
    closed = await _reveal(api, world, world.alice, "contact.phone")
    todo = await CollectivePolicyService(ConsentUOW(profile_sessionmaker)).todo(
        world.alice, {world.collective: returned_at}
    )
    agreed = await _agreed(api, world, world.alice_h, policy)
    reopened = await _reveal(api, world, world.alice, "contact.phone")
    rows = await _sql(
        profile_engine,
        "SELECT action FROM policy_consent WHERE subject_person_id = :p",
        p=world.alice,
    )

    assert (gone.status_code, gone.json()["detail"]) == (404, "PERSON_NOT_FOUND")
    assert state.json()["state"] == "consent_missing"
    assert closed.json()["detail"] == "CONSENT_MISSING"
    [item] = todo
    assert (item.collective_id, item.state) == (world.collective, "consent_missing")
    assert agreed["state"] == "current"
    assert [row.action for row in rows] == ["given", "given"]
    assert reopened.json()["values"] == [PHONE]


async def test_the_list_of_things_to_do_names_empty_fields_without_reading_them(
    api: httpx.AsyncClient,
    world: World,
    profile_engine: AsyncEngine,
    profile_sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    policy = await _published(
        api, world, ["contact.phone", "passport.number", "name_variant.fullname"]
    )
    service = CollectivePolicyService(ConsentUOW(profile_sessionmaker))
    active = {world.collective: JOINED_LONG_AGO}
    journal_before = await _sql(
        profile_engine,
        "SELECT count(*) FROM sensitive_access_log WHERE subject_person_id = :p",
        p=world.alice,
    )

    unanswered = await service.todo(world.alice, active)
    await _agreed(api, world, world.alice_h, policy)
    empty = await service.todo(world.alice, active)
    await _fill(api, world.alice_h, passport=False)
    half = await service.todo(world.alice, active)
    await _fill(api, world.alice_h)
    journal_mid = await _sql(
        profile_engine,
        "SELECT count(*) FROM sensitive_access_log WHERE subject_person_id = :p",
        p=world.alice,
    )
    done = await service.todo(world.alice, active)
    journal_after = await _sql(
        profile_engine,
        "SELECT count(*) FROM sensitive_access_log WHERE subject_person_id = :p",
        p=world.alice,
    )

    [first] = unanswered
    assert (first.state, first.missing_fields) == ("consent_missing", [])
    assert first.policy.text_hash == _hash(policy)
    [second] = empty
    assert second.state == "current"
    assert [f.key for f in second.missing_fields] == [
        "contact.phone",
        "passport.number",
        "name_variant.fullname",
    ]
    [third] = half
    assert [f.key for f in third.missing_fields] == [
        "passport.number",
        "name_variant.fullname",
    ]
    assert done == []
    assert journal_before[0][0] == 0
    assert journal_after == journal_mid


async def test_consent_waits_for_the_pause_after_a_relink(
    api: httpx.AsyncClient,
    world: World,
    profile_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    policy = await _published(api, world, ["contact.phone"])
    monkeypatch.setattr(settings, "LINK_COOLDOWN_HOURS", 48)
    await _sql(
        profile_engine,
        "INSERT INTO person_account_history (id, user_id, old_person_id, "
        "new_person_id, action, source, created_at) VALUES (:id, :u, NULL, :p, "
        "'linked', 'invite', now())",
        id=uuid4(),
        u=uuid4(),
        p=world.alice,
    )

    response = await _consent(api, world, world.alice_h, policy)

    assert (response.status_code, response.json()["detail"]) == (
        409,
        "CONSENT_COOLDOWN",
    )


async def test_the_reads_stop_when_event_does_not_answer(
    api: httpx.AsyncClient, world: World, event: FakeEvent
) -> None:
    policy = await _published(api, world, ["contact.phone"])
    event.down = True

    consent = await _consent(api, world, world.alice_h, policy)
    reveal = await _reveal(api, world, world.alice, "contact.phone")
    exported = await _export(api, world)

    for response in (consent, reveal, exported):
        assert response.status_code == 503
        assert response.json()["detail"] == "EVENT_SERVICE_UNAVAILABLE"


async def test_the_export_is_journaled_and_told_to_every_exported_member(
    api: httpx.AsyncClient, world: World, profile_engine: AsyncEngine
) -> None:
    policy = await _published(api, world, ["contact.phone"])
    await _fill(api, world.alice_h)
    await _agreed(api, world, world.alice_h, policy)

    exported = await _export(api, world)
    journal = await _journal(profile_engine, [policy["id"]])
    [(title, body, data)] = [
        notice
        for notice in await _notices(profile_engine, world.alice)
        if notice.data["kind"] == "consent_export"
    ]

    assert exported.headers["cache-control"] == "no-store"
    rows = [(r.action, r.via, r.subject_person_id, r.fields) for r in journal]
    assert rows == [
        ("export", "consent", None, ["contact.phone"]),
        ("export", "consent", world.alice, ["contact.phone"]),
    ]
    assert title == "Выгрузка ваших данных" and "Телефон" in body
    assert data["policy_id"] == policy["id"]


async def test_a_new_leader_is_announced_to_the_members_who_agreed(
    api: httpx.AsyncClient,
    world: World,
    profile_engine: AsyncEngine,
    profile_sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    policy = await _published(api, world, ["contact.phone"])
    await _agreed(api, world, world.alice_h, policy)
    organizations = OrganizationService(OrganizationUOW(profile_sessionmaker))
    data = OrganizationData(
        id=world.collective,
        name="Ансамбль",
        type="collective",
        principal_id=world.leader,
    )
    await organizations.create([data])
    await organizations.update([data.model_copy(update={"principal_id": world.bob})])
    kind = "collective_leader_changed"

    alice = [
        n for n in await _notices(profile_engine, world.alice) if n.data["kind"] == kind
    ]
    bob = [
        n for n in await _notices(profile_engine, world.bob) if n.data["kind"] == kind
    ]

    [(title, body, _)] = alice
    assert title == "Новый руководитель коллектива"
    assert "«Ансамбль»" in body and "продолжает действовать" in body
    assert bob == []


async def test_the_owner_keeps_passports_in_the_profile_of_v3(
    api: httpx.AsyncClient, world: World, profile_engine: AsyncEngine
) -> None:
    written = await _fill(api, world.alice_h)
    [passport] = written["passports"]
    read = await api.get(f"{V3}/profiles/my", headers=world.alice_h)
    old = await api.get(f"{V2}/profiles/my", headers=world.alice_h)
    changed = await api.put(
        f"{V3}/profiles/my",
        json={
            "surname": "Alice",
            "name": "Ivan",
            "passports": [
                {
                    "id": passport["id"],
                    "number": "4510 000000",
                    "expire_date": "2031-02-03",
                }
            ],
        },
        headers=world.alice_h,
    )
    stored = await _sql(
        profile_engine,
        "SELECT number FROM passport WHERE profile_id = :p",
        p=world.alice,
    )
    removed = await api.put(
        f"{V3}/profiles/my",
        json={"surname": "Alice", "name": "Ivan", "passports": []},
        headers=world.alice_h,
    )
    journal = await _sql(
        profile_engine,
        "SELECT via, fields FROM sensitive_access_log WHERE subject_person_id = :p "
        "AND 'passport.number' = ANY(fields)",
        p=world.alice,
    )

    assert passport["number"] == NUMBER
    assert passport["issued_authority"] == "ОВД Центрального района"
    assert passport["name_variant"]["surname"] == "Ivanova"
    assert read.json()["passports"] == written["passports"]
    assert "passports" not in old.json()
    [kept] = changed.json()["passports"]
    assert (kept["id"], kept["number"], kept["name_variant"]) == (
        passport["id"],
        "4510 000000",
        None,
    )
    [(cipher,)] = stored
    assert b"4510" not in bytes(cipher)
    assert removed.json()["passports"] == []
    assert journal and {row.via for row in journal} == {"self"}
    assert any("name_variant.fullname" in row.fields for row in journal)


async def test_a_passport_may_have_no_expiry_date(
    api: httpx.AsyncClient, world: World, profile_engine: AsyncEngine
) -> None:
    written = await api.put(
        f"{V3}/profiles/my",
        json={
            "surname": "Alice",
            "name": "Ivan",
            "passports": [
                {"number": NUMBER},
                {"number": "4510 111111", "expire_date": "2031-02-03"},
            ],
        },
        headers=world.alice_h,
    )
    assert written.status_code == 200, written.text
    by_number = {p["number"]: p for p in written.json()["passports"]}
    undated, dated = by_number[NUMBER], by_number["4510 111111"]
    stored = await _sql(
        profile_engine,
        "SELECT id, expire_date FROM passport WHERE profile_id = :p",
        p=world.alice,
    )
    read = await api.get(f"{V3}/profiles/my", headers=world.alice_h)
    mine_v1 = await api.get(f"{V1}/passports/my", headers=world.alice_h)
    my_one_v1 = await api.get(
        f"{V1}/passports/my/{undated['id']}", headers=world.alice_h
    )
    all_v1 = await api.get(f"{V1}/passports", params={"limit": 100}, headers=ADMIN)
    one_v1 = await api.get(f"{V1}/passports/{undated['id']}", headers=ADMIN)
    patched = await api.patch(
        f"{V1}/passports/{undated['id']}", json={"is_foreign": True}, headers=ADMIN
    )
    cleared = await api.patch(
        f"{V1}/passports/{dated['id']}", json={"expire_date": None}, headers=ADMIN
    )

    assert undated["expire_date"] is None
    assert dated["expire_date"] == "2031-02-03"
    assert {row.id: row.expire_date for row in stored}[UUID(undated["id"])] is None
    assert {p["id"]: p["expire_date"] for p in read.json()["passports"]} == {
        undated["id"]: None,
        dated["id"]: "2031-02-03",
    }
    assert mine_v1.status_code == 200, mine_v1.text
    assert [p["id"] for p in mine_v1.json()["items"]] == [dated["id"]]
    assert mine_v1.json()["pagination"]["total"] == 1
    assert (my_one_v1.status_code, my_one_v1.json()["detail"]) == (
        404,
        "PASSPORT_NOT_FOUND",
    )
    assert all_v1.status_code == 200, all_v1.text
    listed = {p["id"] for p in all_v1.json()["items"]}
    assert dated["id"] in listed and undated["id"] not in listed
    assert (one_v1.status_code, one_v1.json()["detail"]) == (404, "PASSPORT_NOT_FOUND")
    assert (patched.status_code, patched.json()["detail"]) == (
        404,
        "PASSPORT_NOT_FOUND",
    )
    assert cleared.status_code == 422, cleared.text


async def test_an_empty_expiry_date_is_nothing_to_fill(
    api: httpx.AsyncClient,
    world: World,
    profile_sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    policy = await _published(api, world, ["passport.number", "passport.expire_date"])
    await _agreed(api, world, world.alice_h, policy)
    service = CollectivePolicyService(ConsentUOW(profile_sessionmaker))
    active = {world.collective: JOINED_LONG_AGO}
    before = await service.todo(world.alice, active)
    written = await api.put(
        f"{V3}/profiles/my",
        json={"surname": "Alice", "name": "Ivan", "passports": [{"number": NUMBER}]},
        headers=world.alice_h,
    )
    assert written.status_code == 200, written.text
    after = await service.todo(world.alice, active)
    state = await api.get(_url(world, "consent"), headers=world.alice_h)
    expiry = await _reveal(api, world, world.alice, "passport.expire_date")
    exported = await _export(api, world)

    [item] = before
    assert [f.key for f in item.missing_fields] == [
        "passport.number",
        "passport.expire_date",
    ]
    assert after == []
    assert state.json()["empty_fields"] == []
    assert expiry.status_code == 200, expiry.text
    assert expiry.json()["values"] == [None]
    assert exported.status_code == 200, exported.text
    subjects = exported.json()["subjects"]
    [alice] = [s for s in subjects if s["person_id"] == str(world.alice)]
    assert alice["records"] == [
        {"passport.number": NUMBER, "passport.expire_date": None}
    ]
    assert alice["missing_fields"] == []


async def test_a_passport_with_its_number_fills_whatever_else_it_lacks(
    api: httpx.AsyncClient,
    world: World,
    profile_sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    keys = [
        "passport.number",
        "passport.issued_authority",
        "passport.issued_date",
        "passport.expire_date",
    ]
    policy = await _published(api, world, keys)
    await _agreed(api, world, world.alice_h, policy)
    service = CollectivePolicyService(ConsentUOW(profile_sessionmaker))
    active = {world.collective: JOINED_LONG_AGO}
    before = await service.todo(world.alice, active)
    without_number = await api.put(
        f"{V3}/profiles/my",
        json={
            "surname": "Alice",
            "name": "Ivan",
            "passports": [{"issued_authority": "Consulate of Ruritania"}],
        },
        headers=world.alice_h,
    )
    written = await api.put(
        f"{V3}/profiles/my",
        json={"surname": "Alice", "name": "Ivan", "passports": [{"number": NUMBER}]},
        headers=world.alice_h,
    )
    after = await service.todo(world.alice, active)
    exported = await _export(api, world)

    [item] = before
    assert [f.key for f in item.missing_fields] == keys
    assert without_number.status_code == 422
    assert written.status_code == 200, written.text
    assert after == []
    [alice] = [
        s for s in exported.json()["subjects"] if s["person_id"] == str(world.alice)
    ]
    assert alice["records"] == [
        {
            "passport.number": NUMBER,
            "passport.issued_authority": None,
            "passport.issued_date": None,
            "passport.expire_date": None,
        }
    ]
    assert alice["missing_fields"] == []


async def test_an_optional_field_the_member_has_none_of_is_nothing_to_fill(
    api: httpx.AsyncClient,
    world: World,
    profile_sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    policy = await _published(
        api, world, ["contact.tg", "student.group", "passport.number"]
    )
    await _agreed(api, world, world.alice_h, policy)
    service = CollectivePolicyService(ConsentUOW(profile_sessionmaker))
    active = {world.collective: JOINED_LONG_AGO}
    absent = f"{V3}/profiles/my/absent-fields"

    before = await service.todo(world.alice, active)
    refused = await api.post(
        absent, json={"keys": ["passport.number"]}, headers=world.alice_h
    )
    unknown = await api.post(absent, json={"keys": ["nope"]}, headers=world.alice_h)
    declared = await api.post(
        absent, json={"keys": ["contact.tg"]}, headers=world.alice_h
    )
    no_tg = await service.todo(world.alice, active)
    await _fill(api, world.alice_h)
    no_student = await service.todo(world.alice, active)
    listed = await api.get(absent, headers=world.alice_h)
    state = await api.get(_url(world, "consent"), headers=world.alice_h)
    withdrawn = await api.delete(f"{absent}/contact.tg", headers=world.alice_h)
    again = await service.todo(world.alice, active)
    await api.post(absent, json={"keys": ["contact.tg"]}, headers=world.alice_h)
    filled = await api.put(
        f"{V3}/profiles/my",
        json={
            "surname": "Alice",
            "name": "Ivan",
            "contacts": [{"type": "tg", "value": "@alice"}],
            "passports": [{"number": NUMBER}],
        },
        headers=world.alice_h,
    )
    after_value = await api.get(absent, headers=world.alice_h)

    [item] = before
    assert [(f.key, f.optional) for f in item.missing_fields] == [
        ("contact.tg", True),
        ("student.group", True),
        ("passport.number", False),
    ]
    assert (refused.status_code, refused.json()["detail"]) == (
        422,
        "FIELD_NOT_OPTIONAL",
    )
    assert (unknown.status_code, unknown.json()["detail"]) == (404, "FIELD_NOT_FOUND")
    assert declared.json() == {"keys": ["contact.tg"]}
    [item] = no_tg
    assert [f.key for f in item.missing_fields] == ["student.group", "passport.number"]
    assert no_student == []
    assert listed.json()["keys"] == [
        "contact.tg",
        "student.group",
        "student.student_id",
        "student.study_terms",
    ]
    assert state.json()["empty_fields"] == []
    assert withdrawn.json()["keys"] == [
        "student.group",
        "student.student_id",
        "student.study_terms",
    ]
    [item] = again
    assert [f.key for f in item.missing_fields] == ["contact.tg"]
    assert filled.status_code == 200, filled.text
    assert "contact.tg" not in after_value.json()["keys"]


async def test_anyone_reads_the_policy_in_force_before_joining(
    api: httpx.AsyncClient, world: World
) -> None:
    none = await api.get(_url(world, "policy"), headers=world.outsider_h)
    await _published(api, world, ["contact.phone"])
    latest = await _published(api, world, ["contact.phone", "passport.number"])

    found = await api.get(_url(world, "policy"), headers=world.outsider_h)

    assert none.status_code == 200 and none.json() is None
    assert found.json()["id"] == latest["id"]
    assert [f["key"] for f in found.json()["fields"]] == [
        "contact.phone",
        "passport.number",
    ]


async def test_the_agreement_given_while_joining_is_recorded_for_its_version(
    api: httpx.AsyncClient,
    world: World,
    profile_engine: AsyncEngine,
    profile_sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    service = CollectivePolicyService(ConsentUOW(profile_sessionmaker))
    [(before,)] = await _sql(profile_engine, "SELECT clock_timestamp()")
    nothing = await service.consent_on_joining(
        world.collective, world.alice, uuid4(), "ua", before, JOINED_LONG_AGO
    )
    first = await _published(api, world, ["contact.phone"])
    [(agreed_at,)] = await _sql(profile_engine, "SELECT clock_timestamp()")
    await _published(api, world, ["contact.phone", "passport.number"])
    user_id = uuid4()

    recorded = await service.consent_on_joining(
        world.collective, world.alice, user_id, "pytest-browser/1.0", agreed_at,
        JOINED_LONG_AGO,
    )
    again = await service.consent_on_joining(
        world.collective, world.alice, user_id, None, agreed_at, JOINED_LONG_AGO
    )
    rows = await _sql(
        profile_engine,
        "SELECT policy_id, text_hash, user_agent, actor_user_id "
        "FROM policy_consent WHERE subject_person_id = :p",
        p=world.alice,
    )
    state = await api.get(_url(world, "consent"), headers=world.alice_h)

    assert nothing is None
    assert str(recorded) == str(again) == first["id"]
    [(policy_id, digest, agent, actor)] = rows
    assert (str(policy_id), digest, agent, actor) == (
        first["id"],
        _hash(first),
        "pytest-browser/1.0",
        user_id,
    )
    assert state.json()["state"] == "consent_outdated"
