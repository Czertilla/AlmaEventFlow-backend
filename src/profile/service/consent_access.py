from collections.abc import Collection, Sequence
from datetime import UTC, datetime, timedelta
from profile.access.decision import Via
from profile.dto.access import ViewerDTO
from profile.dto.consent import (
    ConsentSubjectDTO,
    MemberDataDTO,
    MemberFieldDTO,
    PolicyExportDTO,
    RevealedFieldDTO,
)
from profile.enum.access import AccessAction
from profile.enum.consent import ConsentState
from profile.exc.access_request import (
    AccessFieldNotRequested,
    CollectiveNotVerified,
    EventServiceUnavailable,
    NotCollectivePrincipal,
)
from profile.exc.consent import ConsentMissing, PolicyNotFound
from profile.exc.person import PersonNotExistsException
from profile.registry import get_field
from profile.service.access_request import access_fields
from profile.service.consent_rules import (
    Policy,
    ordered,
    require_lead,
    standing,
)
from profile.service.consent_rules import memberships as current_memberships
from profile.service.personal_data import PersonalDataService, access_entry, labels_of
from profile.uow.consent import ConsentUOW
from typing import Any
from uuid import UUID

from core.service.base import BaseService, required_transaction
from core.utils.tz import localize

NOT_PRINCIPAL = "NOT_PRINCIPAL"
COLLECTIVE_NOT_VERIFIED = "COLLECTIVE_NOT_VERIFIED"
EVENT_UNAVAILABLE = "EVENT_UNAVAILABLE"
NOT_MEMBER = "NOT_MEMBER"
CONSENT_MISSING = "CONSENT_MISSING"
NOTICE_EVERY = timedelta(hours=1)


class ConsentAccessService(BaseService[ConsentUOW]):
    """The leader reads what the members agreed to: one field of one member at a
    time, or the whole collective along the latest version. Every read asks event
    again whether the caller leads the confirmed collective and who belongs to it,
    and goes through the journal."""

    @property
    def _personal_data(self) -> PersonalDataService:
        return PersonalDataService(self.uow)

    async def member(
        self, collective_id: UUID, subject_id: UUID, viewer: ViewerDTO
    ) -> MemberDataDTO:
        """Which fields of the member are open to the leader; no values."""
        await require_lead(viewer, collective_id)
        members = await current_memberships(collective_id)
        if subject_id not in members or subject_id == viewer.person_id:
            raise PersonNotExistsException()
        async with self.uow:
            policies = await self._policies(collective_id)
            rows = await self.uow.consents.of_subjects([collective_id], [subject_id])
        found = standing(policies, rows, members[subject_id])
        keys = ordered(key for policy in policies for key in policy.fields)
        return MemberDataDTO(
            collective_id=collective_id,
            person_id=subject_id,
            state=found.state,
            consented_versions=sorted(policy.version for policy in found.valid),
            fields=[
                MemberFieldDTO(
                    key=key, label=get_field(key).label, available=key in found.covered
                )
                for key in keys
            ],
        )

    async def reveal(
        self, collective_id: UUID, subject_id: UUID, key: str, viewer: ViewerDTO
    ) -> RevealedFieldDTO:
        now = datetime.now(UTC)
        async with self.uow:
            policies = await self._policies(collective_id)
        if not any(key in policy.fields for policy in policies):
            raise AccessFieldNotRequested()
        latest = policies[0].id
        members = await self._checked(viewer, collective_id, subject_id, [key], latest)
        if subject_id not in members or subject_id == viewer.person_id:
            await self._refuse(viewer, subject_id, [key], NOT_MEMBER, latest)
            raise PersonNotExistsException()
        records: dict[UUID, list[dict[str, Any]]] = {}
        async with self.uow:
            await self.uow.consents.lock(collective_id, shared=True)
            rows = await self.uow.consents.of_subjects([collective_id], [subject_id])
            found = standing(policies, rows, members[subject_id])
            covering = found.covering(key)
            if covering is not None:
                records = await self._personal_data._read_fields(  # pyright: ignore[reportPrivateUsage]  # composed in this transaction
                    [subject_id], [key]
                )
                await self._journal(
                    viewer, covering, [subject_id], [key], AccessAction.READ, now
                )
                await self.uow.commit()
        if covering is None:
            await self._refuse(viewer, subject_id, [key], CONSENT_MISSING, latest)
            raise ConsentMissing()
        return RevealedFieldDTO(
            key=key,
            label=get_field(key).label,
            values=[
                record[key] for record in records.get(subject_id, []) if key in record
            ],
            policy_version=covering.version,
        )

    async def export(self, collective_id: UUID, viewer: ViewerDTO) -> PolicyExportDTO:
        """Columns are the fields of the latest version; a member's cell is filled
        when a valid consent of theirs, of any version, covers the field."""
        now = datetime.now(UTC)
        async with self.uow:
            policies = await self._policies(collective_id)
        if not policies:
            raise PolicyNotFound()
        latest = policies[0]
        members = await self._checked(
            viewer, collective_id, None, latest.fields, latest.id
        )
        async with self.uow:
            await self.uow.consents.lock(collective_id, shared=True)
            known = sorted(
                person.id
                for person in await self.uow.persons.by_ids(
                    set(members) - {viewer.person_id}
                )
            )
            rows = await self.uow.consents.of_subjects([collective_id], known)
            plans: list[tuple[UUID, list[str], ConsentState | None, list[str]]] = []
            for person_id in known:
                found = standing(
                    policies,
                    [row for row in rows if row.subject_person_id == person_id],
                    members[person_id],
                )
                open_keys = [key for key in latest.fields if key in found.covered]
                missing = [key for key in latest.fields if key not in found.covered]
                reason = (
                    None
                    if not missing
                    else ConsentState.CONSENT_MISSING
                    if not found.valid
                    else ConsentState.CONSENT_OUTDATED
                )
                plans.append((person_id, open_keys, reason, missing))
            records: dict[UUID, list[dict[str, Any]]] = {}
            for keys in {tuple(plan[1]) for plan in plans if plan[1]}:
                records.update(
                    await self._personal_data._read_fields(  # pyright: ignore[reportPrivateUsage]  # composed in this transaction
                        [plan[0] for plan in plans if tuple(plan[1]) == keys], keys
                    )
                )
            await self._personal_data._record(  # pyright: ignore[reportPrivateUsage]  # composed in this transaction
                [
                    access_entry(
                        viewer,
                        None,
                        AccessAction.EXPORT,
                        latest.fields,
                        via=Via.CONSENT,
                        policy_id=latest.id,
                    )
                ]
            )
            for keys in {tuple(plan[1]) for plan in plans if plan[1]}:
                await self._journal(
                    viewer,
                    latest,
                    [plan[0] for plan in plans if tuple(plan[1]) == keys],
                    keys,
                    AccessAction.EXPORT,
                    now,
                    always=True,
                )
            await self.uow.commit()
        return PolicyExportDTO(
            policy_id=latest.id,
            version=latest.version,
            exported_at=now,
            fields=access_fields(latest.fields),
            subjects=[
                ConsentSubjectDTO(
                    person_id=person_id,
                    records=records.get(person_id, []),
                    reason=reason,
                    missing_fields=missing,
                )
                for person_id, _, reason, missing in plans
            ],
        )

    @required_transaction
    async def _policies(self, collective_id: UUID) -> list[Policy]:
        return [
            Policy.of(policy)
            for policy in await self.uow.policies.of_collective(collective_id)
        ]

    async def _checked(
        self,
        viewer: ViewerDTO,
        collective_id: UUID,
        subject_id: UUID | None,
        keys: Collection[str],
        policy_id: UUID,
    ) -> dict[UUID, datetime | None]:
        try:
            await require_lead(viewer, collective_id)
            return await current_memberships(collective_id)
        except NotCollectivePrincipal:
            await self._refuse(viewer, subject_id, keys, NOT_PRINCIPAL, policy_id)
            raise
        except CollectiveNotVerified:
            await self._refuse(
                viewer, subject_id, keys, COLLECTIVE_NOT_VERIFIED, policy_id
            )
            raise
        except EventServiceUnavailable:
            await self._refuse(viewer, subject_id, keys, EVENT_UNAVAILABLE, policy_id)
            raise

    async def _refuse(
        self,
        viewer: ViewerDTO,
        subject_id: UUID | None,
        keys: Collection[str],
        reason: str,
        policy_id: UUID,
    ) -> None:
        await self._personal_data.deny_many(
            [
                access_entry(
                    viewer,
                    subject_id,
                    AccessAction.DENIED,
                    keys,
                    reason,
                    policy_id=policy_id,
                )
            ]
        )

    @required_transaction
    async def _journal(
        self,
        viewer: ViewerDTO,
        policy: Policy,
        subjects: Sequence[UUID],
        keys: Collection[str],
        action: AccessAction,
        now: datetime,
        *,
        always: bool = False,
    ) -> None:
        """A row per subject and a notice to each, at most once an hour per pair of
        leader and member for a single field; an export is always told."""
        told: set[UUID] = set()
        if not always:
            told = await self.uow.access_log.notified_since(
                viewer.user_id, subjects, now - NOTICE_EVERY
            )
        notify = [subject for subject in subjects if subject not in told]
        await self._personal_data._record(  # pyright: ignore[reportPrivateUsage]  # composed in this transaction
            [
                access_entry(
                    viewer,
                    subject,
                    action,
                    keys,
                    via=Via.CONSENT,
                    policy_id=policy.id,
                    notified=subject in notify,
                )
                for subject in subjects
            ]
        )
        if not notify:
            return
        who = await self._personal_data._actor_name(viewer)  # pyright: ignore[reportPrivateUsage]  # composed in this transaction
        local = localize(now)
        verb = "Выгружены" if action == AccessAction.EXPORT else "Открыты"
        body = (
            f"{verb} ваши данные: {labels_of(keys)}. "
            f"Кто: {who}, руководитель коллектива «{policy.collective_name}», "
            f"по вашему согласию на политику (версия {policy.version}). "
            f"Когда: {local:%d.%m.%Y %H:%M} {local.tzname()}."
        )
        await self._personal_data._tell_many(  # pyright: ignore[reportPrivateUsage]  # composed in this transaction
            [
                (
                    subject,
                    "Выгрузка ваших данных"
                    if action == AccessAction.EXPORT
                    else "Просмотр ваших данных",
                    body,
                    {
                        "kind": "consent_export"
                        if action == AccessAction.EXPORT
                        else "consent_read",
                        "collective_id": str(policy.collective_id),
                        "policy_id": str(policy.id),
                    },
                )
                for subject in notify
            ],
            now,
        )
