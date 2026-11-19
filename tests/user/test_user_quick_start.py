import html
import os
import re
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

import httpx
import jwt
import pytest
from _outbox import Outbox
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from support import event_seed as seed
from support.http import api_client, principal

from core.enum.profile import PersonLinkSource
from core.schema.message.mail import SendVerifyMessageRequest
from core.schema.message.profile import PersonData, PersonLinkChangedEvent

PASSWORD = "S3cret-pass"
REQUEST_VERIFY = "/user/v3/auth/request-verify-token"
VERIFY_LINK = re.compile(r'href="https://api\.aef\.czertilla\.ru(/user/v[13]/[^"]+)"')
Maker = async_sessionmaker[AsyncSession]


def _engine(database: str) -> AsyncEngine:
    return create_async_engine(
        f"postgresql+asyncpg://{os.environ['DB_USER']}:{os.environ['DB_PASS']}"
        f"@{os.environ['DB_HOST']}:{os.environ['DB_PORT']}/{database}"
    )


@pytest.fixture
async def event_engine(test_database: None) -> AsyncIterator[AsyncEngine]:
    engine = _engine("event")
    try:
        yield engine
    finally:
        async with engine.begin() as conn:
            await conn.execute(text("TRUNCATE event, location, organization CASCADE"))
        await engine.dispose()


@pytest.fixture
async def profile_engine(test_database: None) -> AsyncIterator[AsyncEngine]:
    engine = _engine("profile")
    try:
        yield engine
    finally:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "TRUNCATE person, person_account_history, organization, diet, "
                    "student_degree, notification_outbox RESTART IDENTITY CASCADE"
                )
            )
        await engine.dispose()


class Wire:
    """Carries what one service publishes to the services that listen to it."""

    def __init__(self, user: Maker, profile: Maker, event: Maker) -> None:
        self.user = user
        self.profile = profile
        self.event = event
        self.persons: list[PersonData] = []
        self.onboardings: list[Any] = []

    async def person_created(self, persons: list[PersonData]) -> None:
        from event.service.person import PersonService
        from event.uow.person import PersonUOW
        from user.service.person import UserPersonEventService
        from user.uow.person import UserPersonUOW

        self.persons.extend(persons)
        await UserPersonEventService(UserPersonUOW(self.user)).create(persons)
        await PersonService(PersonUOW(self.event)).create(persons)

    async def link_changed(self, links: list[Any]) -> None:
        from user.api.kafka.sub.link import on_person_link_changed
        from user.uow.user import UserUOW

        await on_person_link_changed(
            PersonLinkChangedEvent(data=links), UserUOW(self.user)
        )

    async def link_account(
        self,
        user_id: UUID,
        person_id: UUID,
        *,
        source: PersonLinkSource,
        actor_id: UUID | None,
        replace: bool = False,
    ) -> None:
        from profile.service.account import PersonAccountService
        from profile.uow.person import PersonUOW

        await PersonAccountService(PersonUOW(self.profile)).link(
            user_id, person_id, replace=replace, source=source, actor_id=actor_id
        )


@pytest.fixture
def wire(
    monkeypatch: pytest.MonkeyPatch,
    user_sessionmaker: Maker,
    profile_engine: AsyncEngine,
    event_engine: AsyncEngine,
) -> Wire:
    w = Wire(
        user_sessionmaker,
        async_sessionmaker(profile_engine, expire_on_commit=False),
        async_sessionmaker(event_engine, expire_on_commit=False),
    )
    for module in ("person", "my_profile"):
        monkeypatch.setattr(
            f"profile.service.{module}.on_person_created", w.person_created
        )
    for module in ("account", "my_profile"):
        monkeypatch.setattr(
            f"profile.service.{module}.on_person_link_changed", w.link_changed
        )
    monkeypatch.setattr("user.service.user.link_account", w.link_account)

    async def nothing(*_: object, **__: object) -> None:
        return None

    monkeypatch.setattr("event.service.onboarding.send_notification", nothing)
    monkeypatch.setattr("event.service.onboarding.publish", nothing)
    return w


async def _letter(
    monkeypatch: pytest.MonkeyPatch, outbox: Outbox, email: str
) -> str:
    from mail.api.kafka import email as mail

    sent: list[str] = []

    async def capture(subject: str, to: list[str], body: str, what: str) -> None:
        sent.append(body)

    monkeypatch.setattr(mail, "_send", capture)
    address, token = outbox.verify[-1]
    assert address == email
    await mail.send_verify_message(
        SendVerifyMessageRequest(
            email=email, token=token, collective_id=outbox.verify_collectives[-1]
        )
    )
    found = VERIFY_LINK.search(sent[-1])
    assert found is not None, sent[-1]
    return html.unescape(found.group(1))


async def _sign_up(
    client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    outbox: Outbox,
    collective: UUID,
    **extra: object,
) -> tuple[httpx.Response, str]:
    email = "ann@example.com"
    registered = await client.post(
        "/user/v1/auth/register",
        json={"email": email, "password": PASSWORD, "username": "ann", **extra},
    )
    assert registered.status_code == 201, registered.text
    requested = await client.post(
        REQUEST_VERIFY, json={"email": email, "collective_id": str(collective)}
    )
    assert requested.status_code == 202, requested.text
    link = await _letter(monkeypatch, outbox, email)
    page = await client.get(link)
    assert page.status_code == 200
    return registered, page.text


async def _login(client: httpx.AsyncClient) -> str:
    response = await client.post(
        "/user/v1/auth/jwt/login",
        data={"username": "ann@example.com", "password": PASSWORD},
    )
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


def _per(token: str) -> str | None:
    return jwt.decode(token, options={"verify_signature": False})["per"]


async def _join(wire: Wire, token: str, collective: UUID) -> tuple[Any, Any]:
    from event.app.app import app

    headers = {"Authorization": f"Bearer {token}"}
    async with api_client(app, wire.event) as api:
        card = await api.get(f"/event/v3/collectives/{collective}", headers=headers)
        opened = await api.post(
            f"/event/v3/collectives/{collective}/onboarding",
            json={"comment": "Пою тенором"},
            headers=headers,
        )
    assert card.status_code == 200, card.text
    assert opened.status_code == 200, opened.text
    return card.json(), opened.json()["onboarding"]


async def test_a_new_user_joins_through_the_collective_link(
    client: httpx.AsyncClient,
    outbox: Outbox,
    wire: Wire,
    event_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from profile.app.app import app as profile_app

    leader = await seed.person(event_engine, "Leader")
    choir = await seed.collective(event_engine, "Choir", leader)

    _, page = await _sign_up(client, monkeypatch, outbox, choir)
    token = await _login(client)
    async with api_client(profile_app, wire.profile) as profile:
        created = await profile.post(
            "/profile/v2/profiles/my",
            json={"surname": "Ivanova", "name": "Anna"},
            headers={"Authorization": f"Bearer {token}"},
        )
    assert created.status_code == 200, created.text
    person_id = created.json()["id"]
    refreshed = await client.post("/user/v1/auth/jwt/refresh")
    card, onboarding = await _join(wire, refreshed.json()["access_token"], choir)

    assert outbox.verify_collectives == [choir]
    assert f"/auth/login?collective={choir}" in page
    assert _per(token) is None
    assert [str(p.id) for p in wire.persons] == [person_id]
    assert _per(refreshed.json()["access_token"]) == person_id
    assert (card["relation"], card["can_request"]) == ("none", True)
    assert onboarding["status"] == "requested"
    assert onboarding["person"]["surname"] == "Ivanova"


async def test_an_invited_person_skips_the_profile_step(
    client: httpx.AsyncClient,
    outbox: Outbox,
    wire: Wire,
    event_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from profile.app.app import app as profile_app

    admin = principal(superuser=True)
    leader = await seed.person(event_engine, "Leader")
    choir = await seed.collective(event_engine, "Choir", leader)
    async with api_client(profile_app, wire.profile) as profile:
        made = await profile.post(
            "/profile/v1/persons",
            json={"surname": "Petrova", "name": "Olga"},
            headers=admin,
        )
        person_id = made.json()["id"]
        invite = await profile.post(
            f"/profile/v2/persons/{person_id}/invite",
            json={"expires_in": 3600},
            headers=admin,
        )
    assert invite.status_code == 200, invite.text

    registered, page = await _sign_up(
        client, monkeypatch, outbox, choir, invite_token=invite.json()["token"]
    )
    token = await _login(client)
    _, onboarding = await _join(wire, token, choir)

    assert registered.json()["person_id"] == person_id
    assert f"/auth/login?collective={choir}" in page
    assert _per(token) == person_id
    assert onboarding["status"] == "requested"
    assert onboarding["person"]["surname"] == "Petrova"


async def test_the_letter_without_a_collective_keeps_the_old_link(
    client: httpx.AsyncClient,
    outbox: Outbox,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await client.post(
        "/user/v1/auth/register",
        json={"email": "ann@example.com", "password": PASSWORD, "username": "ann"},
    )

    requested = await client.post(REQUEST_VERIFY, json={"email": "ann@example.com"})
    link = await _letter(monkeypatch, outbox, "ann@example.com")
    page = await client.get(link)

    assert requested.status_code == 202
    assert outbox.verify_collectives == [None]
    assert urlsplit(link).path == "/user/v1/auth/v1/verify/email"
    assert page.status_code == 200
    assert "/auth/login\"" in page.text


async def test_the_v3_letter_request_tells_nothing_about_the_address(
    client: httpx.AsyncClient, outbox: Outbox
) -> None:
    collective = str(uuid4())

    nobody = "nobody@example.com"

    unknown = await client.post(
        REQUEST_VERIFY, json={"email": nobody, "collective_id": collective}
    )
    bad = await client.post(
        REQUEST_VERIFY, json={"email": nobody, "collective_id": "x"}
    )

    assert unknown.status_code == 202
    assert outbox.verify == []
    assert bad.status_code == 422


async def test_the_v3_page_passes_only_a_valid_collective_on(
    client: httpx.AsyncClient, outbox: Outbox
) -> None:
    await client.post(
        "/user/v1/auth/register",
        json={"email": "ann@example.com", "password": PASSWORD, "username": "ann"},
    )
    await client.post(REQUEST_VERIFY, json={"email": "ann@example.com"})
    _, token = outbox.verify[-1]

    forged = await client.get(
        "/user/v3/auth/verify/email",
        params={"token": token, "collective": "<script>"},
    )
    collective = uuid4()
    page = await client.get(
        "/user/v3/auth/verify/email",
        params={"token": token, "collective": str(collective)},
    )
    link = re.search(r'href="([^"]+/auth/login[^"]*)"', page.text)

    assert forged.status_code == 422
    assert page.status_code == 200
    assert link is not None
    assert parse_qs(urlsplit(html.unescape(link.group(1))).query) == {
        "collective": [str(collective)]
    }
