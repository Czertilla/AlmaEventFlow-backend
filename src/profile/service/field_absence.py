from collections.abc import Collection
from profile.exc.absence import FieldNotFound, FieldNotOptional
from profile.registry import UnknownFieldError, all_fields, get_field, optional_keys
from profile.uow.my_profile import MyProfileUOW
from uuid import UUID

from core.service.base import BaseService, required_transaction


def _optional(keys: Collection[str]) -> list[str]:
    for key in keys:
        try:
            field = get_field(key)
        except UnknownFieldError:
            raise FieldNotFound() from None
        if not field.optional:
            raise FieldNotOptional()
    return sorted(set(keys))


class FieldAbsenceService(BaseService[MyProfileUOW]):
    """A person says they have no value for an optional field (not a student, no
    Telegram), so a policy that asks for it stops asking. A value that appears
    later takes the declaration's place."""

    @required_transaction
    async def _settle(self, person_id: UUID, *, has_student: bool) -> None:
        if not has_student:
            await self.uow.absences.declare(person_id, optional_keys("student."))
        declared = await self.uow.absences.of_person(person_id)
        filled = await self.uow.registry_rows.filled(
            person_id, [field for field in all_fields() if field.key in declared]
        )
        await self.uow.absences.withdraw(person_id, filled)

    async def read(self, person_id: UUID) -> list[str]:
        async with self.uow:
            return sorted(await self.uow.absences.of_person(person_id))

    async def declare(self, person_id: UUID, keys: Collection[str]) -> list[str]:
        wanted = _optional(keys)
        async with self.uow as uow:
            await uow.absences.declare(person_id, wanted)
            result = sorted(await uow.absences.of_person(person_id))
            await uow.commit()
        return result

    async def withdraw(self, person_id: UUID, key: str) -> list[str]:
        wanted = _optional([key])
        async with self.uow as uow:
            await uow.absences.withdraw(person_id, wanted)
            result = sorted(await uow.absences.of_person(person_id))
            await uow.commit()
        return result
