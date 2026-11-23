from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from profile.api.kafka.pub.person import (
    on_person_created,
    on_person_link_changed,
    on_person_updated,
)
from profile.dto.access import ViewerDTO
from profile.dto.contact import ContactDTO
from profile.dto.diet import DietDTO
from profile.dto.my_profile import (
    MyContactDTO,
    MyNameVariantDTO,
    MyPassportDTO,
    MyPassportReadDTO,
    MyProfileDTO,
    MyProfileWriteDTO,
    MyStudentReadDTO,
)
from profile.dto.student import StudentGroupDTO
from profile.enum.contact import ContactType
from profile.exc.account import (
    AccountLinkOutOfSyncException,
    ProfileAlreadyExistsException,
)
from profile.exc.contact import ContactNotExistsException
from profile.exc.diet import DietNotExistsException
from profile.exc.organization import OrganizationNotExistsException
from profile.exc.passport import PassportNotExistsException
from profile.exc.person import PersonNotExistsException
from profile.exc.student import StudentGroupNotExistsException
from profile.models.passport import PassportORM
from profile.models.student import StudentORM
from profile.repository.profile import ProfileRepo
from profile.service.field_absence import FieldAbsenceService
from profile.service.personal_data import PersonalDataService
from profile.service.reference import ensure_organizations
from profile.uow.my_profile import MyProfileUOW
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from core.dto.base import dto_from_orm
from core.enum.profile import PersonLinkSource
from core.schema.message.profile import PersonData, PersonLinkData
from core.service.base import BaseService, required_transaction

PASSPORT = "passport"
NAME_VARIANT = "name_variant"


def _stored(passport: PassportORM) -> dict[str, Any]:
    return {
        "number": passport.number,
        "expire_date": passport.expire_date,
        "issued_date": passport.issued_date,
        "issued_authority": passport.issued_authority,
    }


def main_flags(contacts: Sequence[MyContactDTO]) -> list[bool]:
    chosen: dict[ContactType, int] = {}
    for position, contact in enumerate(contacts):
        if contact.is_main and contact.type not in chosen:
            chosen[contact.type] = position
    for position, contact in enumerate(contacts):
        chosen.setdefault(contact.type, position)
    return [
        chosen[contact.type] == position for position, contact in enumerate(contacts)
    ]


class MyProfileService(BaseService[MyProfileUOW]):
    @staticmethod
    def _event(profile: MyProfileDTO) -> PersonData:
        return PersonData(
            id=profile.id,
            surname=profile.surname,
            name=profile.name,
            patronymic=profile.patronymic,
        )

    async def _ensure_organizations(self, data: MyProfileWriteDTO) -> None:
        faculty_id = data.student.faculty_id if data.student else None
        await ensure_organizations(self.uow, [data.workplace_id, faculty_id])

    @required_transaction
    async def _check_references(self, data: MyProfileWriteDTO) -> None:
        if data.diet_id is not None and not await self.uow.diets.exists_id(
            data.diet_id
        ):
            raise DietNotExistsException()
        organizations: set[UUID | None] = {data.workplace_id}
        if data.student is not None:
            organizations.add(data.student.faculty_id)
            if not await self.uow.student_groups.exists_id(data.student.group_id):
                raise StudentGroupNotExistsException()
        for organization_id in filter(None, organizations):
            if not await self.uow.organizations.exists_id(organization_id):
                raise OrganizationNotExistsException()

    @required_transaction
    async def _ensure_free(self, user_id: UUID, claimed_person_id: UUID | None) -> None:
        if await self.uow.account_links.get_by_user(user_id) is not None:
            raise ProfileAlreadyExistsException()
        if claimed_person_id is not None and await self.uow.persons.exists_id(
            claimed_person_id
        ):
            raise AccountLinkOutOfSyncException()

    @required_transaction
    async def _write_student(self, person_id: UUID, data: MyProfileWriteDTO) -> None:
        student = data.student
        if student is None:
            await self.uow.students.unenroll(person_id)
            return
        await self.uow.students.enroll_or_update(
            {
                "id": person_id,
                "student_id": student.student_id,
                "group_id": student.group_id,
                "faculty_id": student.faculty_id,
                "is_budget": student.is_budget,
                "is_full": student.is_full,
                "is_active": student.is_active,
            }
        )

    @required_transaction
    async def _write_contacts(self, person_id: UUID, data: MyProfileWriteDTO) -> None:
        existing = {c.id for c in await self.uow.contacts.by_person(person_id)}
        kept: set[UUID] = set()
        now = datetime.now(UTC)
        mains = main_flags(data.contacts)
        for position, contact in enumerate(data.contacts):
            values = {
                "type": contact.type,
                "value": contact.value,
                "is_main": mains[position],
            }
            if contact.id is None:
                await self.uow.contacts.add_one(
                    {
                        "person_id": person_id,
                        "created_at": now + timedelta(microseconds=position),
                        **values,
                    }
                )
                continue
            if contact.id not in existing:
                raise ContactNotExistsException()
            await self.uow.contacts.update_one(contact.id, values, flush=True)
            kept.add(contact.id)
        for contact_id in existing - kept:
            await self.uow.contacts.delete_one(contact_id)

    @required_transaction
    async def _write_profile(self, person_id: UUID, data: MyProfileWriteDTO) -> None:
        await self.uow.profiles.upsert(
            {
                "id": person_id,
                "birthdate": data.birthdate,
                "workplace_id": data.workplace_id,
                "diet_id": data.diet_id,
            }
        )
        await self._write_student(person_id, data)
        await self._write_contacts(person_id, data)
        if data.passports is not None:
            await self._write_passports(person_id, data.passports)

    @required_transaction
    async def _write_passports(
        self, person_id: UUID, passports: Sequence[MyPassportDTO]
    ) -> None:
        existing = {p.id for p in await self.uow.passports.by_profile(person_id)}
        kept: set[UUID] = set()
        personal_data = PersonalDataService(self.uow)
        for passport in passports:
            if passport.id is not None and passport.id not in existing:
                raise PassportNotExistsException()
            passport_id = passport.id or uuid4()
            values: dict[str, Any] = {
                "id": passport_id,
                "profile_id": person_id,
                "number": passport.number,
                "expire_date": passport.expire_date,
                "is_foreign": passport.is_foreign,
                "issued_date": passport.issued_date,
                "issued_authority": passport.issued_authority,
            }
            sealed = await personal_data._seal(  # pyright: ignore[reportPrivateUsage]  # composed in this transaction
                PASSPORT, person_id, passport_id, values
            )
            if passport.id is None:
                await self.uow.passports.add_one(sealed)
            else:
                kept.add(passport_id)
                await self.uow.passports.update_one(passport_id, sealed, flush=True)
            await self._write_name_variant(passport_id, passport.name_variant)
        for passport_id in existing - kept:
            await self.uow.passports.delete_one(passport_id)

    @required_transaction
    async def _write_name_variant(
        self, passport_id: UUID, variant: MyNameVariantDTO | None
    ) -> None:
        if variant is None:
            await self.uow.name_variants.delete_one(passport_id)
            return
        await self.uow.name_variants.upsert(
            {
                "id": passport_id,
                "surname": variant.surname,
                "name": variant.name,
                "patronymic": variant.patronymic,
            }
        )

    @required_transaction
    async def _read_passports(
        self, person_id: UUID, viewer: ViewerDTO
    ) -> list[MyPassportReadDTO]:
        passports = await self.uow.passports.by_profile(person_id)
        opened = await PersonalDataService(self.uow)._open(  # pyright: ignore[reportPrivateUsage]  # composed in this transaction
            PASSPORT,
            [(person_id, p.id, _stored(p)) for p in passports],
            viewer,
            joined={person_id: (NAME_VARIANT,)}
            if any(p.name_variant for p in passports)
            else None,
        )
        return [
            MyPassportReadDTO(
                id=passport.id,
                number=plain["number"],
                expire_date=plain["expire_date"],
                is_foreign=passport.is_foreign,
                issued_date=plain["issued_date"],
                issued_authority=plain["issued_authority"],
                name_variant=MyNameVariantDTO(
                    surname=passport.name_variant.surname,
                    name=passport.name_variant.name,
                    patronymic=passport.name_variant.patronymic,
                )
                if passport.name_variant
                else None,
                created_at=passport.created_at,
                edited_at=passport.edited_at,
            )
            for passport, plain in zip(passports, opened, strict=True)
        ]

    @required_transaction
    async def _read(
        self, person_id: UUID, viewer: ViewerDTO, *, with_passports: bool = False
    ) -> MyProfileDTO:
        person = await self.uow.persons.get_by_id(person_id)
        if person is None:
            raise PersonNotExistsException()
        profile = await self.uow.profiles.get_by_id(person_id, (ProfileRepo.with_diet,))
        student = await self.uow.students.get_by_id(
            person_id, (selectinload(StudentORM.group),)
        )
        if student is not None:
            await PersonalDataService(self.uow)._open(  # pyright: ignore[reportPrivateUsage]  # composed in this transaction
                "student", [(person_id, person_id, {})], viewer
            )
        contacts = await self.uow.contacts.by_person(person_id)
        diet = profile.diet if profile else None
        return MyProfileDTO(
            id=person.id,
            surname=person.surname,
            name=person.name,
            patronymic=person.patronymic,
            birthdate=profile.birthdate if profile else None,
            workplace_id=profile.workplace_id if profile else None,
            diet_id=profile.diet_id if profile else None,
            diet=dto_from_orm(diet, DietDTO) if diet else None,
            student=self._student(student) if student else None,
            contacts=[dto_from_orm(contact, ContactDTO) for contact in contacts],
            created_at=person.created_at,
            edited_at=person.edited_at,
            passports=await self._read_passports(person_id, viewer)
            if with_passports
            else None,
        )

    @staticmethod
    def _student(student: StudentORM) -> MyStudentReadDTO:
        group = student.group
        return MyStudentReadDTO(
            student_id=student.student_id,
            group_id=student.group_id,
            faculty_id=student.faculty_id,
            is_budget=student.is_budget,
            is_full=student.is_full,
            is_active=student.is_active,
            group=dto_from_orm(group, StudentGroupDTO) if group else None,
        )

    async def read(
        self, person_id: UUID, viewer: ViewerDTO, *, with_passports: bool = False
    ) -> MyProfileDTO:
        async with self.uow as uow:
            result = await self._read(
                person_id, viewer, with_passports=with_passports
            )
            await uow.commit()
        return result

    @required_transaction
    async def _create(
        self,
        user_id: UUID,
        data: MyProfileWriteDTO,
        claimed_person_id: UUID | None,
        viewer: ViewerDTO,
    ) -> MyProfileDTO:
        await self._ensure_free(user_id, claimed_person_id)
        await self._check_references(data)
        person = await self.uow.persons.add_n_return(
            {
                "surname": data.surname,
                "name": data.name,
                "patronymic": data.patronymic,
            }
        )
        await self.uow.account_links.add_one(
            {"person_id": person.id, "user_id": user_id}
        )
        await self.uow.account_history.record(
            user_id,
            old_person_id=None,
            new_person_id=person.id,
            source=PersonLinkSource.OWN_PROFILE,
            actor_id=user_id,
        )
        await self._write_profile(person.id, data)
        await FieldAbsenceService(self.uow)._settle(  # pyright: ignore[reportPrivateUsage]  # composed in this transaction
            person.id, has_student=data.student is not None
        )
        return await self._read(
            person.id,
            replace(viewer, person_id=person.id),
            with_passports=data.passports is not None,
        )

    @required_transaction
    async def _replace(
        self, person_id: UUID, data: MyProfileWriteDTO, viewer: ViewerDTO
    ) -> MyProfileDTO:
        await self._check_references(data)
        person = await self.uow.persons.update_one(
            person_id,
            {
                "surname": data.surname,
                "name": data.name,
                "patronymic": data.patronymic,
            },
            flush=True,
        )
        if person is None:
            raise PersonNotExistsException()
        await self._write_profile(person_id, data)
        await FieldAbsenceService(self.uow)._settle(  # pyright: ignore[reportPrivateUsage]  # composed in this transaction
            person_id, has_student=data.student is not None
        )
        return await self._read(
            person_id, viewer, with_passports=data.passports is not None
        )

    async def create(
        self,
        user_id: UUID,
        data: MyProfileWriteDTO,
        viewer: ViewerDTO,
        *,
        claimed_person_id: UUID | None = None,
    ) -> MyProfileDTO:
        await self._ensure_organizations(data)
        try:
            async with self.uow as uow:
                result = await self._create(user_id, data, claimed_person_id, viewer)
                await uow.commit()
        except IntegrityError as exc:
            raise ProfileAlreadyExistsException() from exc
        await on_person_created([self._event(result)])
        await on_person_link_changed(
            [PersonLinkData(user_id=user_id, person_id=result.id)]
        )
        return result

    async def replace(
        self, person_id: UUID, data: MyProfileWriteDTO, viewer: ViewerDTO
    ) -> MyProfileDTO:
        await self._ensure_organizations(data)
        async with self.uow as uow:
            result = await self._replace(person_id, data, viewer)
            await uow.commit()
        await on_person_updated([self._event(result)])
        return result
