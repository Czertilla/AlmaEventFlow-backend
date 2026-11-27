from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import delete, func, insert, literal, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from core.database.sqlalchemy.core import SQLAlchemyRepository
from core.database.sqlalchemy.mixins.repositories import IDRepositoryMixin
from core.enum.notify import TransportTypeEnum
from notify.models.preference import NotificationSettingsORM, NotificationTypeORM
from notify.models.preference import PreferenceORM as Model


class PreferenceRepo(
    SQLAlchemyRepository[Model],
    IDRepositoryMixin[Model, UUID],
):
    model = Model

    async def get_by_user(
        self, user_id: UUID, type_keys: Iterable[str] | None = None
    ) -> list[Model]:
        stmt = select(self.model).where(self.model.user_id == user_id)
        if type_keys is not None:
            stmt = stmt.where(self.model.type_key.in_(list(type_keys)))
        return list((await self.execute(stmt)).scalars().all())

    async def replace_user(
        self,
        user_id: UUID,
        cells: Iterable[tuple[str, TransportTypeEnum, bool]],
    ) -> None:
        await self.execute(delete(self.model).where(self.model.user_id == user_id))
        rows = [
            {
                "user_id": user_id,
                "type_key": type_key,
                "transport": transport,
                "is_enabled": is_enabled,
            }
            for type_key, transport, is_enabled in cells
        ]
        if rows:
            await self.session.execute(insert(self.model), rows)

    async def copy_type(self, source: str, target: str) -> None:
        columns = select(
            func.gen_random_uuid(),
            self.model.user_id,
            literal(target),
            self.model.transport,
            self.model.is_enabled,
            func.now(),
        ).where(self.model.type_key == source)
        stmt = (
            pg_insert(self.model)
            .from_select(
                ["id", "user_id", "type_key", "transport", "is_enabled", "created_at"],
                columns,
                include_defaults=False,
            )
            .on_conflict_do_nothing(constraint="uq_notification_preference_cell")
        )
        await self.execute(stmt)


class NotificationTypeRepo(SQLAlchemyRepository[NotificationTypeORM]):
    model = NotificationTypeORM

    async def register(self, keys: Iterable[str]) -> list[str]:
        values = [{"key": key} for key in keys]
        if not values:
            return []
        stmt = (
            pg_insert(self.model)
            .values(values)
            .on_conflict_do_nothing(index_elements=["key"])
            .returning(self.model.key)
        )
        return list((await self.execute(stmt)).scalars().all())


class NotificationSettingsRepo(SQLAlchemyRepository[NotificationSettingsORM]):
    model = NotificationSettingsORM

    async def fallback_email(self, user_id: UUID) -> bool:
        stmt = select(self.model.fallback_email).where(self.model.user_id == user_id)
        return bool((await self.execute(stmt)).scalar_one_or_none())

    async def set_fallback_email(self, user_id: UUID, value: bool) -> None:
        stmt = pg_insert(self.model).values(user_id=user_id, fallback_email=value)
        await self.execute(
            stmt.on_conflict_do_update(
                index_elements=["user_id"], set_={"fallback_email": value}
            )
        )
