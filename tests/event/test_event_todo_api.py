from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from support import event_seed as seed
from support.http import principal

from core.enum.profile import ConsentState
from core.enum.rpc import ProfileRPC
from core.schema.message.event import CollectiveActiveMembersRequest
from core.schema.message.notify import NotificationRequest
from core.schema.message.profile import (
    ConsentTodoData,
    ConsentTodoRequest,
    ConsentTodoResponse,
    PolicyFieldData,
)
from event.api.kafka.sub.visibility import on_collective_active_members
from event.uow.collective_access import CollectiveAccessUOW

JOINED = datetime(2020, 1, 1, tzinfo=UTC)
V1 = "/event/v1"
V3 = "/event/v3"
ADMIN = principal(superuser=True)


class FakeProfile:
    def __init__(self) -> None:
        self.requests: list[ConsentTodoRequest] = []
        self.items: list[ConsentTodoData] = []
        self.down = False

    async def __call__(
        self, topic: str, request: BaseModel, model: Any, **_: Any
    ) -> ConsentTodoResponse:
        assert topic == ProfileRPC.CONSENT_TODO
        assert isinstance(request, ConsentTodoRequest)
        self.requests.append(request)
        if self.down:
            raise TimeoutError
        return ConsentTodoResponse(items=self.items)


@pytest.fixture
def profile(monkeypatch: pytest.MonkeyPatch) -> FakeProfile:
    fake = FakeProfile()
    monkeypatch.setattr("event.service.todo.rpc_call", fake)
    return fake


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[NotificationRequest]:
    sent: list[NotificationRequest] = []

    async def record(request: NotificationRequest) -> None:
        sent.append(request)

    monkeypatch.setattr("event.service.member.send_notification", record)
    return sent


def _todo(
    collective: UUID,
    state: ConsentState = ConsentState.CONSENT_MISSING,
    missing_fields: list[PolicyFieldData] | None = None,
) -> ConsentTodoData:
    return ConsentTodoData(
        collective_id=collective,
        collective_name="Choir",
        policy_id=uuid4(),
        version=2,
        text="Политика доступа",
        text_hash="0" * 64,
        fields=[PolicyFieldData(key="contact.phone", label="Телефон")],
        state=state,
        missing_fields=missing_fields or [],
    )


async def _activated(engine: AsyncEngine, member_id: UUID) -> Any:
    async with engine.begin() as conn:
        return (
            await conn.execute(
                text("SELECT activated_at FROM member WHERE id = :id"),
                {"id": member_id},
            )
        ).scalar_one()


async def _backdate(engine: AsyncEngine, member_id: UUID) -> None:
    """The Docker VM clock steps back now and then; an old join keeps the order."""
    async with engine.begin() as conn:
        await conn.execute(text("ALTER TABLE member DISABLE TRIGGER member_activation"))
        await conn.execute(
            text("UPDATE member SET activated_at = :at WHERE id = :id"),
            {"at": JOINED, "id": member_id},
        )
        await conn.execute(text("ALTER TABLE member ENABLE TRIGGER member_activation"))


async def test_a_membership_remembers_when_it_became_active_last(
    api: httpx.AsyncClient,
    event_engine: AsyncEngine,
    event_sessionmaker: async_sessionmaker[AsyncSession],
    sent: list[NotificationRequest],
) -> None:
    leader = await seed.person(event_engine, "Leader")
    singer = await seed.person(event_engine, "Singer")
    choir = await seed.collective(event_engine, "Choir", leader)
    member = await seed.member(event_engine, singer, choir)
    await _backdate(event_engine, member)
    joined = await _activated(event_engine, member)

    left = await api.patch(
        f"{V1}/members/{member}", json={"is_active": False}, headers=ADMIN
    )
    while_away = await _activated(event_engine, member)
    renamed = await api.patch(
        f"{V1}/members/{member}", json={"is_active": False}, headers=ADMIN
    )
    still_away = await _activated(event_engine, member)
    returned = await api.patch(
        f"{V1}/members/{member}", json={"is_active": True}, headers=ADMIN
    )
    back = await _activated(event_engine, member)
    response = await on_collective_active_members(
        CollectiveActiveMembersRequest(collective_id=choir),
        CollectiveAccessUOW(event_sessionmaker),
    )

    assert left.status_code == renamed.status_code == returned.status_code == 200
    assert joined == JOINED
    assert while_away == still_away == joined
    assert back > joined
    assert response.data is not None
    assert response.data.person_ids == [singer]
    [active] = response.data.members
    assert (active.person_id, active.activated_at) == (singer, back)
    [notice] = sent
    assert notice.person_ids == [singer]
    assert notice.title == "Вы снова в коллективе"
    assert "«Choir»" in notice.body
    assert notice.data["kind"] == "member_returned"


async def test_the_todo_list_gathers_marks_and_consents_in_one_answer(
    api: httpx.AsyncClient, event_engine: AsyncEngine, profile: FakeProfile
) -> None:
    leader = await seed.person(event_engine, "Leader")
    singer = await seed.person(event_engine, "Singer")
    choir = await seed.collective(event_engine, "Choir", leader)
    band = await seed.collective(event_engine, "Band", singer)
    member = await seed.member(event_engine, singer, choir)
    concert = await seed.event(event_engine, "Concert", seed.day(1), [choir])
    await seed.attendance(event_engine, concert.of(choir), member)
    profile.items = [
        _todo(choir),
        _todo(
            choir,
            state=ConsentState.CURRENT,
            missing_fields=[PolicyFieldData(key="passport.number", label="Паспорт")],
        ),
    ]

    response = await api.get(
        f"{V3}/me/todo", headers=principal(person_id=singer, user_id=uuid4())
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["unavailable"] == []
    kinds = [(item["kind"], item["id"].split(":")[0]) for item in body["items"]]
    assert kinds == [
        ("attendance", "attendance"),
        ("consent", "consent"),
        ("fill_fields", "fill_fields"),
    ]
    attendance, consent, fill = body["items"]
    assert attendance["event"]["id"] == str(concert.id)
    assert consent["collective_name"] == "Choir"
    assert consent["consent"]["state"] == "consent_missing"
    assert consent["consent"]["fields"] == [
        {"key": "contact.phone", "label": "Телефон", "optional": False}
    ]
    assert fill["fill"]["fields"] == [
        {"key": "passport.number", "label": "Паспорт", "optional": False}
    ]
    [asked] = profile.requests
    assert asked.person_id == singer
    assert [m.collective_id for m in asked.memberships] == [choir]
    assert band not in {m.collective_id for m in asked.memberships}


async def test_the_todo_list_survives_a_silent_profile(
    api: httpx.AsyncClient, event_engine: AsyncEngine, profile: FakeProfile
) -> None:
    leader = await seed.person(event_engine, "Leader")
    singer = await seed.person(event_engine, "Singer")
    choir = await seed.collective(event_engine, "Choir", leader)
    await seed.member(event_engine, singer, choir)
    profile.down = True

    response = await api.get(
        f"{V3}/me/todo", headers=principal(person_id=singer, user_id=uuid4())
    )

    assert response.status_code == 200, response.text
    assert response.json() == {
        "items": [],
        "unavailable": ["consent", "fill_fields"],
    }


async def test_an_inactive_membership_is_not_asked_about(
    api: httpx.AsyncClient, event_engine: AsyncEngine, profile: FakeProfile
) -> None:
    leader = await seed.person(event_engine, "Leader")
    retired = await seed.person(event_engine, "Retired")
    choir = await seed.collective(event_engine, "Choir", leader)
    await seed.member(event_engine, retired, choir, active=False)

    response = await api.get(
        f"{V3}/me/todo", headers=principal(person_id=retired, user_id=uuid4())
    )
    nobody = await api.get(f"{V3}/me/todo", headers=principal(user_id=uuid4()))

    assert response.json()["items"] == []
    assert nobody.json() == {"items": [], "unavailable": []}
    assert profile.requests == []


async def test_a_broken_channel_is_on_the_v4_list_only(
    api: httpx.AsyncClient, event_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    from core.enum.notify import ChannelFamily, ChannelState, TransportTypeEnum
    from core.enum.rpc import NotifyRPC
    from core.schema.message.notify import ChannelIssueData, ChannelIssuesResponse

    notify_down = False

    async def rpc(topic: str, request: BaseModel, model: Any, **_: Any) -> Any:
        if topic == ProfileRPC.CONSENT_TODO:
            return ConsentTodoResponse(items=[])
        assert topic == NotifyRPC.CHANNEL_ISSUES
        if notify_down:
            raise TimeoutError
        return ChannelIssuesResponse(
            items=[
                ChannelIssueData(
                    transport=TransportTypeEnum.telegram,
                    label="Telegram",
                    family=ChannelFamily.messenger,
                    state=ChannelState.broken,
                )
            ]
        )

    monkeypatch.setattr("event.service.todo.rpc_call", rpc)
    singer = await seed.person(event_engine, "Singer")
    headers = principal(person_id=singer, user_id=uuid4())

    v4 = await api.get("/event/v4/me/todo", headers=headers)
    v3 = await api.get(f"{V3}/me/todo", headers=headers)
    notify_down = True
    silent = await api.get("/event/v4/me/todo", headers=headers)

    assert v4.status_code == 200, v4.text
    items = v4.json()["items"]
    assert [(i["id"], i["kind"], i["channel"]["state"]) for i in items] == [
        ("channel:telegram", "channel", "broken")
    ]
    assert v3.json() == {"items": [], "unavailable": []}
    assert silent.json()["unavailable"] == ["channel"]
