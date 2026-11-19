from profile.api.kafka.sub.account import on_person_accounts
from profile.uow.person import PersonUOW
from uuid import UUID, uuid4

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from support.http import AsPerson, principal

from core.schema.message.profile import PersonAccountsRequest

V1 = "/profile/v1"
V2 = "/profile/v2"
V3 = "/profile/v3"
ADMIN = principal(superuser=True)


async def _person(api: httpx.AsyncClient, surname: str) -> UUID:
    response = await api.post(
        f"{V1}/persons", json={"surname": surname, "name": "Ivan"}, headers=ADMIN
    )
    assert response.status_code == 200, response.text
    return UUID(response.json()["id"])


async def _contact(
    api: httpx.AsyncClient, me: dict[str, str], kind: str, value: str
) -> None:
    response = await api.post(
        f"{V1}/contacts/my",
        json={"type": kind, "value": value, "is_main": True},
        headers=me,
    )
    assert response.status_code == 200, response.text


async def test_a_stranger_sees_only_the_contacts_the_owner_opened(
    api: httpx.AsyncClient, as_person: AsPerson
) -> None:
    leader = await _person(api, "Leader")
    as_leader = await as_person(leader)
    await _contact(api, as_leader, "tg", "@leader")
    await _contact(api, as_leader, "phone", "+70000000000")
    stranger = principal(person_id=uuid4())

    hidden = await api.get(f"{V3}/persons/{leader}/contacts", headers=stranger)
    opened = await api.put(
        f"{V2}/visibility/my/contact.tg",
        json={"audience": "all_users"},
        headers=as_leader,
    )
    shown = await api.get(f"{V3}/persons/{leader}/contacts", headers=stranger)
    own = await api.get(f"{V3}/persons/{leader}/contacts", headers=as_leader)
    admin = await api.get(f"{V3}/persons/{leader}/contacts", headers=ADMIN)
    unverified = await api.get(
        f"{V3}/persons/{leader}/contacts",
        headers=principal(person_id=uuid4(), verified=False),
    )
    unknown = await api.get(f"{V3}/persons/{uuid4()}/contacts", headers=stranger)

    assert hidden.status_code == 200
    assert hidden.json() == []
    assert opened.status_code == 200, opened.text
    assert shown.json() == [{"type": "tg", "value": "@leader", "is_main": True}]
    assert {c["type"] for c in own.json()} == {"tg", "phone"}
    assert {c["type"] for c in admin.json()} == {"tg", "phone"}
    assert unverified.status_code == 403
    assert unknown.json() == []


async def test_profile_tells_which_persons_have_an_account(
    api: httpx.AsyncClient,
    as_person: AsPerson,
    profile_sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    linked = await _person(api, "Linked")
    await as_person(linked)
    alone = await _person(api, "Alone")

    response = await on_person_accounts(
        PersonAccountsRequest(person_ids=[linked, alone, uuid4()]),
        PersonUOW(profile_sessionmaker),
    )

    assert response.data is not None
    assert response.data.person_ids == [linked]
