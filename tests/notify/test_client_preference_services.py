from uuid import uuid4

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from core.enum.notify import NotificationType, TransportTypeEnum
from notify import kinds
from notify.dto.client import ClientCreateDTO
from notify.dto.preference import (
    CellDTO,
    PreferenceItemDTO,
    PreferenceMatrixDTO,
    PreferenceMatrixPatchDTO,
    PreferencesDTO,
    PreferencesUpdateDTO,
)
from notify.exc import (
    ClientNotExistsException,
    NotificationTypeUnknownException,
    NotificationTypeWithoutChannelException,
    NotificationTypeWithoutConnectedChannelException,
    TransportNotSupportedException,
    WebPushClientInvalidException,
)
from notify.models.preference import NotificationTypeORM
from notify.service.client import ClientService
from notify.service.preference import PreferenceService
from notify.transport import registry
from notify.uow.client import ClientUOW
from notify.uow.preference import PreferenceUOW

Maker = async_sessionmaker[AsyncSession]
SUBSCRIPTION = {"p256dh": "key", "auth": "secret"}


def _client(
    endpoint: str = "https://push.example/a",
    *,
    label: str | None = None,
    transport: TransportTypeEnum = TransportTypeEnum.webpush,
    payload: dict[str, str] | None = None,
) -> ClientCreateDTO:
    return ClientCreateDTO(
        endpoint=endpoint,
        transport=transport,
        label=label,
        payload=dict(SUBSCRIPTION) if payload is None else payload,
    )


async def test_client_registration_round_trip(sessionmaker_: Maker) -> None:
    user_id = uuid4()
    service = ClientService(ClientUOW(sessionmaker_))

    created = await service.register(user_id, _client(label="Laptop"))

    assert created.transport == TransportTypeEnum.webpush
    assert (created.endpoint, created.label, created.is_active) == (
        "https://push.example/a",
        "Laptop",
        True,
    )
    assert await service.list_my(user_id) == [created]
    assert await service.list_my(uuid4()) == []

    await service.delete(user_id, created.id)
    assert await service.list_my(user_id) == []


async def test_registering_the_same_endpoint_updates_the_client(
    sessionmaker_: Maker,
) -> None:
    user_id = uuid4()
    service = ClientService(ClientUOW(sessionmaker_))

    first = await service.register(user_id, _client(label="old"))
    again = await service.register(user_id, _client(label="new"))

    assert again.id == first.id
    assert again.label == "new"
    assert len(await service.list_my(user_id)) == 1


async def test_client_with_an_incomplete_webpush_payload_is_rejected(
    sessionmaker_: Maker,
) -> None:
    service = ClientService(ClientUOW(sessionmaker_))

    with pytest.raises(WebPushClientInvalidException):
        await service.register(uuid4(), _client(payload={"p256dh": "key"}))


async def test_client_for_an_unsupported_transport_is_rejected(
    sessionmaker_: Maker,
) -> None:
    unsupported = next((t for t in TransportTypeEnum if registry.get(t) is None), None)
    if unsupported is None:
        pytest.skip("every transport type is registered")
    service = ClientService(ClientUOW(sessionmaker_))

    with pytest.raises(TransportNotSupportedException):
        await service.register(uuid4(), _client(transport=unsupported))


async def test_deleting_somebody_elses_client_is_rejected(sessionmaker_: Maker) -> None:
    service = ClientService(ClientUOW(sessionmaker_))
    created = await service.register(uuid4(), _client())

    with pytest.raises(ClientNotExistsException):
        await service.delete(uuid4(), created.id)


def _enabled(preferences: PreferencesDTO) -> dict[TransportTypeEnum, bool]:
    return {item.transport: item.is_enabled for item in preferences.preferences}


def _row(matrix: PreferenceMatrixDTO, key: str) -> dict[TransportTypeEnum, bool]:
    found = next(t for t in matrix.types if t.key == key)
    return {item.transport: item.is_enabled for item in found.channels}


EMAIL = TransportTypeEnum.email
WEBPUSH = TransportTypeEnum.webpush
TELEGRAM = TransportTypeEnum.telegram


async def test_matrix_defaults_keep_email_for_security_only(
    sessionmaker_: Maker,
) -> None:
    service = PreferenceService(PreferenceUOW(sessionmaker_))

    matrix = await service.get_matrix(uuid4())

    assert [t.key for t in matrix.types] == [spec.key for spec in kinds.SPECS]
    assert {c.transport for c in matrix.channels} == {
        t.type for t in registry.all_transports()
    }
    assert _row(matrix, NotificationType.security_login)[EMAIL] is True
    assert _row(matrix, NotificationType.other)[EMAIL] is False
    assert all(any(_row(matrix, t.key).values()) for t in matrix.types)
    assert matrix.fallback_email is False


async def test_patch_changes_only_the_given_cells(sessionmaker_: Maker) -> None:
    user_id = uuid4()
    service = PreferenceService(PreferenceUOW(sessionmaker_))
    before = await service.get_matrix(user_id)

    saved = await service.patch_matrix(
        user_id,
        PreferenceMatrixPatchDTO(
            cells=[CellDTO(NotificationType.other, EMAIL, True)],
            fallback_email=True,
        ),
    )

    assert _row(saved, NotificationType.other)[EMAIL] is True
    assert saved.fallback_email is True
    for spec in kinds.SPECS:
        if spec.key != NotificationType.other:
            assert _row(saved, spec.key) == _row(before, spec.key)
    assert await service.get_matrix(user_id) == saved


async def test_a_type_keeps_at_least_one_channel(sessionmaker_: Maker) -> None:
    service = PreferenceService(PreferenceUOW(sessionmaker_))
    off = [
        CellDTO(NotificationType.other, t.type, False)
        for t in registry.all_transports()
    ]

    with pytest.raises(NotificationTypeWithoutChannelException):
        await service.patch_matrix(uuid4(), PreferenceMatrixPatchDTO(cells=off))


async def test_a_security_type_keeps_a_connected_channel(sessionmaker_: Maker) -> None:
    user_id = uuid4()
    service = PreferenceService(PreferenceUOW(sessionmaker_))
    only_telegram = [
        CellDTO(NotificationType.security_login, EMAIL, False),
        CellDTO(NotificationType.security_login, WEBPUSH, False),
        CellDTO(NotificationType.security_login, TELEGRAM, True),
    ]
    quiet_only_telegram = [
        CellDTO(NotificationType.other, t.type, t.type == TELEGRAM)
        for t in registry.all_transports()
    ]

    with pytest.raises(NotificationTypeWithoutConnectedChannelException):
        await service.patch_matrix(
            user_id, PreferenceMatrixPatchDTO(cells=only_telegram)
        )
    await ClientService(ClientUOW(sessionmaker_)).register(user_id, _client())
    push_only = await service.patch_matrix(
        user_id,
        PreferenceMatrixPatchDTO(
            cells=[CellDTO(NotificationType.security_login, EMAIL, False)]
        ),
    )
    quiet = await service.patch_matrix(
        user_id, PreferenceMatrixPatchDTO(cells=quiet_only_telegram)
    )

    assert _row(push_only, NotificationType.security_login)[WEBPUSH] is True
    assert _row(quiet, NotificationType.other)[TELEGRAM] is True
    login = next(t for t in quiet.types if t.key == NotificationType.security_login)
    assert login.essential


async def test_an_unknown_type_is_rejected(sessionmaker_: Maker) -> None:
    service = PreferenceService(PreferenceUOW(sessionmaker_))

    with pytest.raises(NotificationTypeUnknownException):
        await service.patch_matrix(
            uuid4(),
            PreferenceMatrixPatchDTO(cells=[CellDTO("nope", EMAIL, True)]),
        )


async def test_a_new_type_starts_as_a_copy_of_other(sessionmaker_: Maker) -> None:
    user_id = uuid4()
    service = PreferenceService(PreferenceUOW(sessionmaker_))
    await service.patch_matrix(
        user_id,
        PreferenceMatrixPatchDTO(
            cells=[
                CellDTO(NotificationType.other, EMAIL, True),
                CellDTO(NotificationType.other, WEBPUSH, False),
                CellDTO(NotificationType.other, TELEGRAM, True),
            ]
        ),
    )
    async with sessionmaker_() as session:
        await session.execute(
            delete(NotificationTypeORM).where(
                NotificationTypeORM.key == NotificationType.event_attendance
            )
        )
        await session.commit()

    added = await service.sync_types()

    matrix = await service.get_matrix(user_id)
    assert added == [NotificationType.event_attendance]
    assert _row(matrix, NotificationType.event_attendance) == _row(
        matrix, NotificationType.other
    )
    assert await service.sync_types() == []


async def test_v1_switches_a_channel_everywhere_but_leaves_email(
    sessionmaker_: Maker,
) -> None:
    user_id = uuid4()
    service = PreferenceService(PreferenceUOW(sessionmaker_))

    saved = await service.set_my(
        user_id,
        PreferencesUpdateDTO(
            preferences=[
                PreferenceItemDTO(transport=EMAIL, is_enabled=False),
                PreferenceItemDTO(transport=TELEGRAM, is_enabled=False),
            ]
        ),
    )

    matrix = await service.get_matrix(user_id)
    assert _enabled(saved)[EMAIL] is True
    assert _enabled(saved)[TELEGRAM] is False
    assert all(not _row(matrix, t.key)[TELEGRAM] for t in matrix.types)
    assert _row(matrix, NotificationType.security_login)[EMAIL] is True
    assert await service.get_my(user_id) == saved
