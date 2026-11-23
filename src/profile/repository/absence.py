from collections.abc import Collection
from profile.models.absence import ProfileFieldAbsenceORM as Model
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert

from core.database.sqlalchemy.core import SQLAlchemyRepository


class AbsenceRepo(SQLAlchemyRepository[Model]):
    """The fields a person said they have no value for."""

    model = Model

    async def of_person(self, person_id: UUID) -> set[str]:
        stmt = select(Model.field_key).where(Model.person_id == person_id)
        return set((await self.execute(stmt)).scalars().all())

    async def declare(self, person_id: UUID, keys: Collection[str]) -> None:
        if not keys:
            return
        await self.execute(
            insert(Model)
            .values(
                [{"person_id": person_id, "field_key": key} for key in keys]
            )
            .on_conflict_do_nothing(index_elements=["person_id", "field_key"])
        )

    async def withdraw(self, person_id: UUID, keys: Collection[str]) -> None:
        if not keys:
            return
        await self.execute(
            delete(Model).where(
                Model.person_id == person_id, Model.field_key.in_(list(keys))
            )
        )
