from collections.abc import Iterable
from logging import getLogger
from uuid import UUID

from core.enum.notify import TransportTypeEnum
from core.service.base import BaseService, required_transaction
from notify import kinds
from notify.dto.preference import (
    CellDTO,
    ChannelDTO,
    PreferenceItemDTO,
    PreferenceMatrixDTO,
    PreferenceMatrixPatchDTO,
    PreferencesDTO,
    PreferencesUpdateDTO,
    TypePreferenceDTO,
)
from notify.exc import (
    NotificationTypeUnknownException,
    NotificationTypeWithoutChannelException,
    TransportNotSupportedException,
)
from notify.transport import registry
from notify.transport.base import BaseTransport
from notify.uow.preference import PreferenceUOW

logger = getLogger(__name__)

Matrix = dict[str, dict[TransportTypeEnum, bool]]


def _transports() -> list[TransportTypeEnum]:
    return [transport.type for transport in registry.all_transports()]


class PreferenceService(BaseService[PreferenceUOW]):
    """A user's matrix of notification types and channels. Every type keeps at
    least one channel on; a type new to the database starts as a copy of the
    user's ``other`` row."""

    async def sync_types(self) -> list[str]:
        async with self.uow as uow:
            added = await self._register_types()
            await uow.commit()
        if added:
            logger.info("New notification types: %s", ", ".join(added))
        return added

    async def get_matrix(self, user_id: UUID) -> PreferenceMatrixDTO:
        async with self.uow:
            return await self._read(user_id, await self._matrix(user_id))

    async def patch_matrix(
        self, user_id: UUID, patch: PreferenceMatrixPatchDTO
    ) -> PreferenceMatrixDTO:
        async with self.uow as uow:
            matrix = await self._matrix(user_id)
            self._apply(matrix, patch.cells)
            await self._save(user_id, matrix, patch.fallback_email)
            result = await self._read(user_id, matrix)
            await uow.commit()
        return result

    async def get_my(self, user_id: UUID) -> PreferencesDTO:
        async with self.uow:
            matrix = await self._matrix(user_id)
        return self._any(matrix)

    async def set_my(
        self, user_id: UUID, update: PreferencesUpdateDTO
    ) -> PreferencesDTO:
        """The v1 switch of a channel, applied to every type. Email is left as
        it is: a v1 client always sends it on."""
        cells = [
            CellDTO(spec.key, item.transport, item.is_enabled)
            for item in update.preferences
            if item.transport != TransportTypeEnum.email
            and registry.get(item.transport) is not None
            for spec in kinds.SPECS
        ]
        async with self.uow as uow:
            matrix = await self._matrix(user_id)
            self._apply(matrix, cells)
            await self._save(user_id, matrix)
            await uow.commit()
        return self._any(matrix)

    @required_transaction
    async def _register_types(self) -> list[str]:
        added = await self.uow.notification_types.register(
            spec.key for spec in kinds.SPECS
        )
        for key in added:
            if key != kinds.OTHER:
                await self.uow.preferences.copy_type(kinds.OTHER, key)
        return added

    @required_transaction
    async def _matrix(self, user_id: UUID) -> Matrix:
        stored = {
            (row.type_key, row.transport): row.is_enabled
            for row in await self.uow.preferences.get_by_user(user_id)
        }
        transports = _transports()
        return {
            spec.key: kinds.effective(spec, transports, stored)
            for spec in kinds.SPECS
        }

    @staticmethod
    def _apply(matrix: Matrix, cells: Iterable[CellDTO]) -> None:
        for cell in cells:
            row = matrix.get(cell.type)
            if row is None:
                raise NotificationTypeUnknownException()
            if cell.transport not in row:
                raise TransportNotSupportedException()
            row[cell.transport] = cell.is_enabled
        if not all(any(row.values()) for row in matrix.values()):
            raise NotificationTypeWithoutChannelException()

    @required_transaction
    async def _save(
        self, user_id: UUID, matrix: Matrix, fallback_email: bool | None = None
    ) -> None:
        await self._register_types()
        if fallback_email is not None:
            await self.uow.notification_settings.set_fallback_email(
                user_id, fallback_email
            )
        await self.uow.preferences.replace_user(
            user_id,
            [
                (key, transport, enabled)
                for key, row in matrix.items()
                for transport, enabled in row.items()
            ],
        )

    @required_transaction
    async def _read(self, user_id: UUID, matrix: Matrix) -> PreferenceMatrixDTO:
        return PreferenceMatrixDTO(
            types=[
                TypePreferenceDTO(
                    key=spec.key,
                    label=spec.label,
                    group=spec.group,
                    channels=[
                        PreferenceItemDTO(transport=transport, is_enabled=enabled)
                        for transport, enabled in matrix[spec.key].items()
                    ],
                )
                for spec in kinds.SPECS
            ],
            channels=[
                ChannelDTO(
                    transport=transport.type,
                    label=transport.label,
                    is_available=transport.is_available(),
                    is_connected=await self._connected(user_id, transport),
                )
                for transport in registry.all_transports()
            ],
            fallback_email=await self.uow.notification_settings.fallback_email(
                user_id
            ),
        )

    @required_transaction
    async def _connected(self, user_id: UUID, transport: BaseTransport) -> bool:
        if transport.requires_client:
            return bool(await self.uow.clients.get_active(user_id, transport.type))
        account = await self.uow.accounts.get_by_id(user_id)
        return account is not None and bool(account.email)

    @staticmethod
    def _any(matrix: Matrix) -> PreferencesDTO:
        return PreferencesDTO(
            preferences=[
                PreferenceItemDTO(
                    transport=transport,
                    is_enabled=any(row[transport] for row in matrix.values()),
                )
                for transport in _transports()
            ]
        )
