from collections.abc import Collection, Sequence
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from support import event_seed as seed
from support.http import principal

from core.config.settings import settings
from core.schema.message.notify import NotificationRequest
from core.schema.message.org import OrganizationData
from core.schema.message.profile import OnboardingConsentRequest
from core.utils.live import LiveEvent, LiveTopic
from event.service.organization import OrganizationService
from event.uow.organization import OrganizationUOW

V1 = "/event/v1"
V3 = "/event/v3"
ADMIN = principal(superuser=True)


class FakeAccounts:
    def __init__(self) -> None:
        self.without: set[UUID] = set()
        self.down = False

    async def __call__(self, person_ids: Sequence[UUID]) -> set[UUID]:
        if self.down:
            raise TimeoutError
        return {p for p in person_ids if p not in self.without}


@pytest.fixture
def accounts(monkeypatch: pytest.MonkeyPatch) -> FakeAccounts:
    fake = FakeAccounts()
    monkeypatch.setattr("event.service.onboarding.persons_with_account", fake)
    return fake


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[NotificationRequest]:
    sent: list[NotificationRequest] = []

    async def record(request: NotificationRequest) -> None:
        sent.append(request)

    monkeypatch.setattr("event.service.onboarding.send_notification", record)
    return sent


@pytest.fixture
def pushed(monkeypatch: pytest.MonkeyPatch) -> list[tuple[set[UUID], LiveEvent]]:
    pushed: list[tuple[set[UUID], LiveEvent]] = []

    async def record(people: Collection[UUID], event: LiveEvent) -> None:
        pushed.append((set(people), event))

    monkeypatch.setattr("event.service.onboarding.publish", record)
    return pushed


@pytest.fixture
def consents(monkeypatch: pytest.MonkeyPatch) -> list[OnboardingConsentRequest]:
    calls: list[OnboardingConsentRequest] = []

    async def record(
        topic: str, request: OnboardingConsentRequest, *args: Any, **kwargs: Any
    ) -> None:
        calls.append(request)

    monkeypatch.setattr("event.service.onboarding.rpc_call", record)
    return calls


class World:
    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine

    async def setup(self, *, verified: bool = True) -> None:
        self.leader = await seed.person(self.engine, "Leader")
        self.candidate = await seed.person(self.engine, "Candidate", "Anna")
        self.choir = await seed.collective(
            self.engine, "Choir", self.leader, verified=verified
        )
        self.as_leader = principal(person_id=self.leader)
        self.as_candidate = principal(person_id=self.candidate)


@pytest.fixture
async def world(
    event_engine: AsyncEngine,
    accounts: FakeAccounts,
    sent: list[NotificationRequest],
    pushed: list[tuple[set[UUID], LiveEvent]],
) -> World:
    w = World(event_engine)
    await w.setup()
    return w


async def _members(engine: AsyncEngine, collective: UUID, person: UUID) -> list[Any]:
    async with engine.begin() as conn:
        return list(
            (
                await conn.execute(
                    text(
                        "SELECT id, is_active FROM member "
                        "WHERE collective_id = :c AND person_id = :p"
                    ),
                    {"c": collective, "p": person},
                )
            ).all()
        )


async def _request(api: httpx.AsyncClient, w: World, comment: str | None = None) -> Any:
    response = await api.post(
        f"{V3}/collectives/{w.choir}/onboarding",
        json={"comment": comment},
        headers=w.as_candidate,
    )
    assert response.status_code == 200, response.text
    return response.json()


async def test_a_request_accepted_by_the_leader_makes_one_member(
    api: httpx.AsyncClient,
    event_engine: AsyncEngine,
    world: World,
    sent: list[NotificationRequest],
    pushed: list[tuple[set[UUID], LiveEvent]],
) -> None:
    w = world
    opened = await _request(api, w, "  Пою тенором  ")
    onboarding = opened["onboarding"]
    todo = await api.get(f"{V3}/me/todo", headers=w.as_leader)
    listed = await api.get(f"{V3}/onboardings", headers=w.as_leader)
    accepted = await api.post(
        f"{V3}/onboardings/{onboarding['id']}/accept",
        json={"comment": "Ждём"},
        headers=w.as_leader,
    )
    again = await api.post(
        f"{V3}/onboardings/{onboarding['id']}/accept", json={}, headers=w.as_leader
    )

    assert onboarding["status"] == "requested"
    assert onboarding["awaiting"] == "leader"
    assert onboarding["my_side"] == "candidate"
    assert onboarding["person"]["surname"] == "Candidate"
    assert opened["entries"][0]["kind"] == "request"
    assert opened["entries"][0]["body"] == "Пою тенором"
    assert opened["actions"] == {
        "accept": False,
        "decline": False,
        "withdraw": True,
        "message": True,
        "report": True,
    }
    [item] = [i for i in todo.json()["items"] if i["kind"] == "onboarding"]
    assert item["id"] == f"onboarding:{onboarding['id']}"
    assert item["onboarding"]["my_side"] == "leader"
    assert listed.json()["items"][0]["id"] == onboarding["id"]
    assert accepted.status_code == again.status_code == 200
    body = accepted.json()
    assert body["onboarding"]["status"] == "accepted"
    assert body["onboarding"]["closed_at"] is not None
    assert [e["kind"] for e in body["entries"]] == ["request", "accept"]
    assert again.json()["onboarding"]["member_id"] == body["onboarding"]["member_id"]
    [member] = await _members(event_engine, w.choir, w.candidate)
    assert str(member.id) == body["onboarding"]["member_id"]
    assert member.is_active
    assert [n.title for n in sent] == [
        "Запрос на вступление",
        "Вас приняли в коллектив",
    ]
    assert sent[0].person_ids == [w.leader]
    assert sent[1].person_ids == [w.candidate]
    topics = [(people, e.topic) for people, e in pushed]
    assert ({w.leader, w.candidate}, LiveTopic.ONBOARDING) in topics
    assert ({w.leader, w.candidate}, LiveTopic.TODO) in topics


async def test_an_invitation_the_candidate_accepts(
    api: httpx.AsyncClient, event_engine: AsyncEngine, world: World
) -> None:
    w = world
    invited = await api.post(
        f"{V3}/collectives/{w.choir}/invites",
        json={"person_id": str(w.candidate)},
        headers=w.as_leader,
    )
    onboarding_id = invited.json()["onboarding"]["id"]
    todo = await api.get(f"{V3}/me/todo", headers=w.as_candidate)
    leader_accepts = await api.post(
        f"{V3}/onboardings/{onboarding_id}/accept", json={}, headers=w.as_leader
    )
    accepted = await api.post(
        f"{V3}/onboardings/{onboarding_id}/accept", json={}, headers=w.as_candidate
    )

    assert invited.status_code == 200, invited.text
    assert invited.json()["onboarding"]["status"] == "invited"
    assert [i["kind"] for i in todo.json()["items"]] == ["onboarding"]
    assert leader_accepts.status_code == 409
    assert leader_accepts.json()["detail"] == "ONBOARDING_NOT_YOUR_TURN"
    assert accepted.json()["onboarding"]["status"] == "accepted"
    assert len(await _members(event_engine, w.choir, w.candidate)) == 1


async def test_the_candidate_s_consent_reaches_profile_once_they_are_a_member(
    api: httpx.AsyncClient,
    event_engine: AsyncEngine,
    world: World,
    consents: list[OnboardingConsentRequest],
) -> None:
    w = world
    requested = await api.post(
        f"{V3}/collectives/{w.choir}/onboarding",
        json={"consent": True},
        headers={**w.as_candidate, "User-Agent": "pytest-browser/1.0"},
    )
    waiting = list(consents)
    await api.post(
        f"{V3}/onboardings/{requested.json()['onboarding']['id']}/accept",
        json={"consent": True},
        headers=w.as_leader,
    )
    silent = await seed.person(event_engine, "Silent")
    other = await seed.person(event_engine, "Other")
    for person, body in ((silent, {}), (other, {"consent": True})):
        invited = await api.post(
            f"{V3}/collectives/{w.choir}/invites",
            json={"person_id": str(person)},
            headers=w.as_leader,
        )
        await api.post(
            f"{V3}/onboardings/{invited.json()['onboarding']['id']}/accept",
            json=body,
            headers=principal(person_id=person),
        )
    async with event_engine.begin() as conn:
        entries = (
            await conn.execute(
                text(
                    "SELECT person_id, kind FROM onboarding_entry "
                    "WHERE consent AND collective_id = :c ORDER BY created_at"
                ),
                {"c": w.choir},
            )
        ).all()

    assert requested.status_code == 200, requested.text
    assert waiting == []
    first, second = consents
    [member] = await _members(event_engine, w.choir, w.candidate)
    assert (first.collective_id, first.person_id) == (w.choir, w.candidate)
    assert first.user_agent == "pytest-browser/1.0"
    assert first.agreed_at <= first.activated_at
    assert member.is_active
    assert second.person_id == other
    assert [(row.person_id, row.kind) for row in entries] == [
        (w.candidate, "request"),
        (other, "accept"),
    ]


async def test_an_onboarding_cannot_start_for_the_leader_a_member_or_a_former_one(
    api: httpx.AsyncClient, event_engine: AsyncEngine, world: World
) -> None:
    w = world
    member = await seed.person(event_engine, "Member")
    former = await seed.person(event_engine, "Former")
    await seed.member(event_engine, member, w.choir)
    await seed.member(event_engine, former, w.choir, active=False)

    own = await api.post(
        f"{V3}/collectives/{w.choir}/onboarding", json={}, headers=w.as_leader
    )
    again = await api.post(
        f"{V3}/collectives/{w.choir}/onboarding",
        json={},
        headers=principal(person_id=member),
    )
    back = await api.post(
        f"{V3}/collectives/{w.choir}/invites",
        json={"person_id": str(former)},
        headers=w.as_leader,
    )

    for response in (own, again, back):
        assert response.status_code == 409
        assert response.json()["detail"] == "ONBOARDING_ALREADY_MEMBER"


async def test_one_open_onboarding_per_pair(
    api: httpx.AsyncClient, world: World
) -> None:
    w = world
    await _request(api, w)

    twice = await api.post(
        f"{V3}/collectives/{w.choir}/onboarding", json={}, headers=w.as_candidate
    )
    invite = await api.post(
        f"{V3}/collectives/{w.choir}/invites",
        json={"person_id": str(w.candidate)},
        headers=w.as_leader,
    )

    assert twice.status_code == invite.status_code == 409
    assert (
        twice.json()["detail"] == invite.json()["detail"] == "ONBOARDING_ALREADY_OPEN"
    )


async def test_an_unconfirmed_or_closed_collective_takes_no_request(
    api: httpx.AsyncClient, event_engine: AsyncEngine, world: World
) -> None:
    w = world
    draft = await seed.collective(event_engine, "Draft", w.leader, verified=False)
    unconfirmed = await api.post(
        f"{V3}/collectives/{draft}/onboarding", json={}, headers=w.as_candidate
    )
    invite = await api.post(
        f"{V3}/collectives/{draft}/invites",
        json={"person_id": str(w.candidate)},
        headers=w.as_leader,
    )
    closing = await api.put(
        f"{V3}/collectives/{w.choir}/intake",
        json={"is_open": False},
        headers=w.as_leader,
    )
    closed = await api.post(
        f"{V3}/collectives/{w.choir}/onboarding", json={}, headers=w.as_candidate
    )
    card = await api.get(f"{V3}/collectives/{w.choir}", headers=w.as_candidate)
    invited_anyway = await api.post(
        f"{V3}/collectives/{w.choir}/invites",
        json={"person_id": str(w.candidate)},
        headers=w.as_leader,
    )

    assert unconfirmed.json()["detail"] == "ONBOARDING_UNAVAILABLE"
    assert invite.status_code == 403
    assert invite.json()["detail"] == "COLLECTIVE_NOT_VERIFIED"
    assert closing.json() == {"collective_id": str(w.choir), "is_open": False}
    assert closed.status_code == 409
    assert closed.json()["detail"] == "ONBOARDING_UNAVAILABLE"
    assert "is_open" not in card.json()
    assert card.json()["can_request"] is False
    assert invited_anyway.status_code == 200


async def test_the_refused_side_waits_and_the_other_may_change_its_mind(
    api: httpx.AsyncClient, world: World
) -> None:
    w = world
    opened = await _request(api, w)
    declined = await api.post(
        f"{V3}/onboardings/{opened['onboarding']['id']}/decline",
        json={"comment": "Состав набран"},
        headers=w.as_leader,
    )
    retry = await api.post(
        f"{V3}/collectives/{w.choir}/onboarding", json={}, headers=w.as_candidate
    )
    card = await api.get(f"{V3}/collectives/{w.choir}", headers=w.as_candidate)
    changed_mind = await api.post(
        f"{V3}/collectives/{w.choir}/invites",
        json={"person_id": str(w.candidate)},
        headers=w.as_leader,
    )

    assert declined.json()["onboarding"]["status"] == "declined"
    assert declined.json()["actions"]["message"] is False
    assert retry.status_code == 409
    assert retry.json()["detail"] == "ONBOARDING_COOLDOWN"
    assert card.json()["retry_after"] is not None
    assert card.json()["can_request"] is False
    assert changed_mind.status_code == 200


async def test_a_withdrawal_is_the_opener_s_and_starts_its_cooldown(
    api: httpx.AsyncClient, world: World
) -> None:
    w = world
    opened = await _request(api, w)
    onboarding_id = opened["onboarding"]["id"]
    by_leader = await api.post(
        f"{V3}/onboardings/{onboarding_id}/withdraw", json={}, headers=w.as_leader
    )
    own_accept = await api.post(
        f"{V3}/onboardings/{onboarding_id}/accept", json={}, headers=w.as_candidate
    )
    withdrawn = await api.post(
        f"{V3}/onboardings/{onboarding_id}/withdraw", json={}, headers=w.as_candidate
    )
    after = await api.post(
        f"{V3}/onboardings/{onboarding_id}/accept", json={}, headers=w.as_leader
    )
    retry = await api.post(
        f"{V3}/collectives/{w.choir}/onboarding", json={}, headers=w.as_candidate
    )

    assert by_leader.json()["detail"] == "ONBOARDING_NOT_YOUR_TURN"
    assert own_accept.json()["detail"] == "ONBOARDING_NOT_YOUR_TURN"
    assert withdrawn.json()["onboarding"]["status"] == "withdrawn"
    assert after.status_code == 409
    assert after.json()["detail"] == "ONBOARDING_CLOSED"
    assert retry.json()["detail"] == "ONBOARDING_COOLDOWN"


async def test_requests_and_invitations_have_a_daily_limit(
    api: httpx.AsyncClient,
    event_engine: AsyncEngine,
    world: World,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    w = world
    monkeypatch.setattr(settings, "ONBOARDING_REQUESTS_PER_DAY", 1)
    monkeypatch.setattr(settings, "ONBOARDING_INVITES_PER_DAY", 1)
    band = await seed.collective(event_engine, "Band", w.leader)
    other = await seed.person(event_engine, "Other")
    await _request(api, w)

    second = await api.post(
        f"{V3}/collectives/{band}/onboarding", json={}, headers=w.as_candidate
    )
    first_invite = await api.post(
        f"{V3}/collectives/{band}/invites",
        json={"person_id": str(other)},
        headers=w.as_leader,
    )
    third = await seed.person(event_engine, "Third")
    second_invite = await api.post(
        f"{V3}/collectives/{band}/invites",
        json={"person_id": str(third)},
        headers=w.as_leader,
    )

    assert second.status_code == 429
    assert first_invite.status_code == 200
    assert second_invite.status_code == 429


async def test_an_unanswered_onboarding_expires(
    api: httpx.AsyncClient, event_engine: AsyncEngine, world: World
) -> None:
    w = world
    opened = await _request(api, w)
    onboarding_id = opened["onboarding"]["id"]
    async with event_engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE onboarding SET expires_at = clock_timestamp() - interval "
                "'1 minute' WHERE id = :id"
            ),
            {"id": onboarding_id},
        )

    read = await api.get(f"{V3}/onboardings/{onboarding_id}", headers=w.as_leader)
    todo = await api.get(f"{V3}/me/todo", headers=w.as_leader)
    again = await api.post(
        f"{V3}/collectives/{w.choir}/onboarding", json={}, headers=w.as_candidate
    )

    assert read.json()["onboarding"]["status"] == "expired"
    assert [e["kind"] for e in read.json()["entries"]] == ["request", "expire"]
    assert read.json()["entries"][1]["author_side"] == "system"
    assert [i for i in todo.json()["items"] if i["kind"] == "onboarding"] == []
    assert again.status_code == 200


async def test_an_invitation_needs_an_account_that_takes_invitations(
    api: httpx.AsyncClient,
    event_engine: AsyncEngine,
    world: World,
    accounts: FakeAccounts,
) -> None:
    w = world
    stranger = await seed.person(event_engine, "Stranger")
    shy = await seed.person(event_engine, "Shy")
    accounts.without.add(stranger)
    blocked = await api.put(
        f"{V3}/me/intake",
        json={"accepts_invites": False},
        headers=principal(person_id=shy),
    )

    no_account = await api.post(
        f"{V3}/collectives/{w.choir}/invites",
        json={"person_id": str(stranger)},
        headers=w.as_leader,
    )
    refused = await api.post(
        f"{V3}/collectives/{w.choir}/invites",
        json={"person_id": str(shy)},
        headers=w.as_leader,
    )
    unknown = await api.post(
        f"{V3}/collectives/{w.choir}/invites",
        json={"person_id": str(uuid4())},
        headers=w.as_leader,
    )
    not_leader = await api.post(
        f"{V3}/collectives/{w.choir}/invites",
        json={"person_id": str(stranger)},
        headers=w.as_candidate,
    )
    accounts.down = True
    down = await api.post(
        f"{V3}/collectives/{w.choir}/invites",
        json={"person_id": str(w.candidate)},
        headers=w.as_leader,
    )

    assert blocked.json() == {"accepts_invites": False}
    assert no_account.json()["detail"] == refused.json()["detail"]
    assert refused.json()["detail"] == "ONBOARDING_UNAVAILABLE"
    assert unknown.status_code == 404
    assert not_leader.status_code == 403
    assert down.status_code == 503
    assert down.json()["detail"] == "PROFILE_SERVICE_UNAVAILABLE"


async def test_both_sides_write_within_limits_and_others_see_nothing(
    api: httpx.AsyncClient,
    event_engine: AsyncEngine,
    world: World,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    w = world
    monkeypatch.setattr(settings, "ONBOARDING_MESSAGES_PER_HOUR", 2)
    stranger = principal(person_id=await seed.person(event_engine, "Stranger"))
    opened = await _request(api, w)
    one = f"{V3}/onboardings/{opened['onboarding']['id']}"

    first = await api.post(
        f"{one}/messages", json={"body": "Когда репетиция?"}, headers=w.as_candidate
    )
    reply = await api.post(
        f"{one}/messages", json={"body": "В среду"}, headers=w.as_leader
    )
    await api.post(f"{one}/messages", json={"body": "Спасибо"}, headers=w.as_candidate)
    flood = await api.post(
        f"{one}/messages", json={"body": "Ещё"}, headers=w.as_candidate
    )
    blank = await api.post(f"{one}/messages", json={"body": "   "}, headers=w.as_leader)
    long = await api.post(
        f"{one}/messages", json={"body": "x" * 1001}, headers=w.as_leader
    )
    peek = await api.get(one, headers=stranger)
    poke = await api.post(f"{one}/messages", json={"body": "Привет"}, headers=stranger)
    admin = await api.get(one, headers=ADMIN)

    assert first.status_code == reply.status_code == 200
    assert [e["author_side"] for e in reply.json()["entries"]] == [
        "candidate",
        "candidate",
        "leader",
    ]
    assert reply.json()["onboarding"]["last_entry"]["body"] == "В среду"
    assert flood.status_code == 429
    assert blank.status_code == long.status_code == 422
    assert peek.status_code == poke.status_code == 404
    assert admin.status_code == 200
    assert admin.json()["onboarding"]["my_side"] is None
    assert admin.json()["actions"]["message"] is False


async def test_the_feed_is_append_only(
    api: httpx.AsyncClient, event_engine: AsyncEngine, world: World
) -> None:
    opened = await _request(api, world)

    with pytest.raises(DBAPIError, match="append-only"):
        async with event_engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE onboarding_entry SET body = 'x' WHERE onboarding_id = :id"
                ),
                {"id": opened["onboarding"]["id"]},
            )
    with pytest.raises(DBAPIError, match="append-only"):
        async with event_engine.begin() as conn:
            await conn.execute(
                text("DELETE FROM onboarding_entry WHERE onboarding_id = :id"),
                {"id": opened["onboarding"]["id"]},
            )


async def test_a_side_reports_the_other_once_and_superusers_read_it(
    api: httpx.AsyncClient, world: World
) -> None:
    w = world
    opened = await _request(api, w)
    one = f"{V3}/onboardings/{opened['onboarding']['id']}"

    reported = await api.post(
        f"{one}/report", json={"reason": "Спам"}, headers=w.as_leader
    )
    twice = await api.post(
        f"{one}/report", json={"reason": "Опять"}, headers=w.as_leader
    )
    listed = await api.get(f"{V3}/onboarding-reports", headers=ADMIN)
    forbidden = await api.get(f"{V3}/onboarding-reports", headers=w.as_leader)

    assert reported.status_code == 200
    assert twice.json()["detail"] == "ONBOARDING_ALREADY_REPORTED"
    mine = [
        r
        for r in listed.json()["items"]
        if r["onboarding_id"] == opened["onboarding"]["id"]
    ]
    assert [(r["reporter_side"], r["reason"], r["collective_name"]) for r in mine] == [
        ("leader", "Спам", "Choir")
    ]
    assert forbidden.status_code == 403


async def test_the_directory_finds_collectives_and_says_where_the_caller_stands(
    api: httpx.AsyncClient, event_engine: AsyncEngine, world: World
) -> None:
    w = world
    university = uuid4()
    async with event_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO organization (id, name, type) "
                "VALUES (:id, 'State University', 'university')"
            ),
            {"id": university},
        )
        await conn.execute(
            text("UPDATE collective SET university_id = :u WHERE id = :c"),
            {"u": university, "c": w.choir},
        )
    band = await seed.collective(event_engine, "Band", w.leader)
    await seed.member(event_engine, w.candidate, band)

    found = await api.get(
        f"{V3}/collectives",
        params={"university_id": str(university)},
        headers=w.as_candidate,
    )
    by_name = await api.get(
        f"{V3}/collectives", params={"search": "ban"}, headers=w.as_candidate
    )
    for_leader = await api.get(f"{V3}/collectives/{w.choir}", headers=w.as_leader)
    missing = await api.get(f"{V3}/collectives/{uuid4()}", headers=w.as_candidate)
    await _request(api, w)
    requested = await api.get(f"{V3}/collectives/{w.choir}", headers=w.as_candidate)

    [choir] = found.json()["items"]
    assert choir["id"] == str(w.choir)
    assert choir["university_name"] == "State University"
    assert choir["relation"] == "none"
    assert choir["can_request"] is True
    assert choir["principal_id"] == str(w.leader)
    [band_card] = by_name.json()["items"]
    assert band_card["relation"] == "member"
    assert band_card["member_count"] == 1
    assert band_card["can_request"] is False
    assert for_leader.json()["relation"] == "principal"
    assert missing.status_code == 404
    assert requested.json()["relation"] == "requested"
    assert requested.json()["onboarding_id"] is not None


async def test_the_directory_filters_and_sorts(
    api: httpx.AsyncClient, event_engine: AsyncEngine, world: World
) -> None:
    w = world
    band = await seed.collective(event_engine, "Band", w.leader)
    await seed.member(event_engine, w.candidate, band)
    orphan = await seed.collective(event_engine, "Archive")
    await api.put(
        f"{V3}/collectives/{w.choir}/intake", json={"is_open": False}, headers=ADMIN
    )
    ours = {str(w.choir), str(band), str(orphan)}

    async def names(**params: Any) -> list[str]:
        response = await api.get(
            f"{V3}/collectives",
            params={**params, "limit": 100},
            headers=w.as_candidate,
        )
        assert response.status_code == 200, response.text
        return [c["name"] for c in response.json()["items"] if c["id"] in ours]

    assert await names(order_by="-name") == ["Choir", "Band", "Archive"]
    assert (await names(order_by="-member_count"))[0] == "Band"
    assert await names(joined="true") == ["Band"]
    assert await names(joined="false") == ["Archive", "Choir"]
    assert await names(is_open="true") == ["Archive", "Band"]
    assert await names(is_open="false") == ["Choir"]
    wrong = await api.get(
        f"{V3}/collectives", params={"order_by": "id"}, headers=w.as_candidate
    )
    assert wrong.status_code == 422


async def test_only_the_leader_and_superusers_touch_the_intake(
    api: httpx.AsyncClient, world: World
) -> None:
    w = world
    read = await api.get(f"{V3}/collectives/{w.choir}/intake", headers=w.as_leader)
    stranger = await api.put(
        f"{V3}/collectives/{w.choir}/intake",
        json={"is_open": False},
        headers=w.as_candidate,
    )
    admin = await api.put(
        f"{V3}/collectives/{w.choir}/intake", json={"is_open": False}, headers=ADMIN
    )
    mine = await api.get(f"{V3}/me/intake", headers=w.as_candidate)
    no_person = await api.get(f"{V3}/me/intake", headers=principal())

    assert read.json()["is_open"] is True
    assert stranger.status_code == 403
    assert admin.json()["is_open"] is False
    assert mine.json() == {"accepts_invites": True}
    assert no_person.status_code == 403


async def test_a_leader_no_longer_adds_members_directly(
    api: httpx.AsyncClient, world: World
) -> None:
    w = world
    body = {"person_id": str(w.candidate), "roles": []}

    own = await api.post(
        f"{V1}/me/collectives/{w.choir}/members", json=body, headers=w.as_leader
    )
    plain = await api.post(
        f"{V1}/members",
        json={**body, "collective_id": str(w.choir)},
        headers=w.as_leader,
    )
    admin = await api.post(
        f"{V1}/members", json={**body, "collective_id": str(w.choir)}, headers=ADMIN
    )

    assert own.status_code == plain.status_code == 403
    assert admin.status_code == 200


async def test_the_projection_keeps_the_university_of_a_collective_only(
    event_engine: AsyncEngine, event_sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    university, faculty, collective = uuid4(), uuid4(), uuid4()
    service = OrganizationService(OrganizationUOW(event_sessionmaker))

    await service.create(
        [
            OrganizationData(id=university, name="State", type="university"),
            OrganizationData(
                id=faculty, name="Physics", type="faculty", university_id=university
            ),
            OrganizationData(
                id=collective, name="Choir", type="collective", university_id=university
            ),
        ]
    )
    async with event_engine.begin() as conn:
        row = (
            await conn.execute(
                text("SELECT university_id FROM collective WHERE id = :id"),
                {"id": collective},
            )
        ).one()
    await service.update(
        [
            OrganizationData(
                id=collective, name="Choir!", type="collective", university_id=faculty
            )
        ]
    )
    async with event_engine.begin() as conn:
        moved = (
            await conn.execute(
                text("SELECT university_id FROM collective WHERE id = :id"),
                {"id": collective},
            )
        ).one()

    assert row.university_id == university
    assert moved.university_id == faculty
