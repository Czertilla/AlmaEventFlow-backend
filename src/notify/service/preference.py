from collections.abc import Iterable
from logging import getLogger
from uuid import UUID

from core.enum.notify import ChannelState, TransportTypeEnum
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
    NotificationTypeWithoutConnectedChannelException,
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
            states = await self._states(user_id)
            self._check_reachable(matrix, states, {cell.type for cell in patch.cells})
            await self._save(user_id, matrix, patch.fallback_email)
            result = await self._read(user_id, matrix, states)
            await uow.commit()
        return result

    async def channel_issues(self, user_id: UUID) -> list[ChannelDTO]:
        """Channels that stopped working for the account (a blocked bot)."""
        async with self.uow:
            states = await self._states(user_id)
        return [
            ChannelDTO(
                transport=transport.type,
                label=transport.label,
                family=transport.family,
                is_available=transport.is_available(),
                state=states[transport.type],
            )
            for transport in registry.all_transports()
            if states[transport.type] == ChannelState.broken
        ]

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

    @staticmethod
    def _check_reachable(
        matrix: Matrix,
        states: dict[TransportTypeEnum, ChannelState],
        touched: set[str],
    ) -> None:
        """An essential type that a patch touches keeps a connected channel on."""
        for spec in kinds.SPECS:
            if not spec.essential or spec.key not in touched:
                continue
            row = matrix[spec.key]
            if not any(
                enabled and states.get(transport) == ChannelState.connected
                for transport, enabled in row.items()
            ):
                raise NotificationTypeWithoutConnectedChannelException()

    @required_transaction
    async def _states(self, user_id: UUID) -> dict[TransportTypeEnum, ChannelState]:
        return {
            transport.type: await self._state(user_id, transport)
            for transport in registry.all_transports()
        }

    @required_transaction
    async def _read(
        self,
        user_id: UUID,
        matrix: Matrix,
        states: dict[TransportTypeEnum, ChannelState] | None = None,
    ) -> PreferenceMatrixDTO:
        if states is None:
            states = await self._states(user_id)
        return PreferenceMatrixDTO(
            types=[
                TypePreferenceDTO(
                    key=spec.key,
                    label=spec.label,
                    group=spec.group,
                    essential=spec.essential,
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
                    family=transport.family,
                    is_available=transport.is_available(),
                    state=states[transport.type],
                )
                for transport in registry.all_transports()
            ],
            fallback_email=await self.uow.notification_settings.fallback_email(
                user_id
            ),
        )

    @required_transaction
    async def _state(self, user_id: UUID, transport: BaseTransport) -> ChannelState:
        if transport.requires_client:
            clients = await self.uow.clients.get_active(user_id, transport.type)
            if any(client.failure is None for client in clients):
                return ChannelState.connected
            return ChannelState.broken if clients else ChannelState.not_connected
        account = await self.uow.accounts.get_by_id(user_id)
        if account is not None and account.email:
            return ChannelState.connected
        return ChannelState.not_connected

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
