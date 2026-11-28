from collections.abc import Collection, Mapping, Sequence
from datetime import UTC, datetime
from profile.dto.access import ViewerDTO
from profile.dto.consent import (
    ConsentCreateDTO,
    ConsentStateDTO,
    ConsentTodoDTO,
    MyConsentDTO,
    PolicyCreateDTO,
    PolicyDTO,
)
from profile.enum.consent import ConsentAction, ConsentState
from profile.exc.access_request import AccessCommentLength, AccessFieldNotGrantable
from profile.exc.consent import (
    ConsentCooldown,
    ConsentNotGiven,
    NotCollectiveMember,
    PolicyNotFound,
    PolicyOutdated,
    PolicyTextMismatch,
    PolicyUnchanged,
)
from profile.registry import get_field, grantable_fields, optional_keys
from profile.service.access_request import access_fields
from profile.service.consent_rules import (
    Policy,
    Standing,
    by_collective,
    labels,
    memberships,
    policy_text,
    require_lead,
    standing,
    text_hash,
)
from profile.service.link_cooldown import link_cooldown_left
from profile.service.personal_data import PersonalDataService
from profile.uow.consent import ConsentUOW
from uuid import UUID

from core.config.settings import settings
from core.service.base import BaseService, required_transaction
from core.utils import live

USER_AGENT_MAX = 512


def policy_dto(policy: Policy) -> PolicyDTO:
    return PolicyDTO(
        id=policy.id,
        collective_id=policy.collective_id,
        collective_name=policy.collective_name,
        version=policy.version,
        comment=policy.comment,
        text=policy.text,
        text_hash=policy.text_hash,
        fields=access_fields(policy.fields),
        created_at=policy.created_at,
    )


def _policy_fields(keys: Sequence[str]) -> list[str]:
    allowed = {field.key for field in grantable_fields()}
    if not keys or len(set(keys)) != len(keys) or not set(keys) <= allowed:
        raise AccessFieldNotGrantable()
    return [field.key for field in grantable_fields() if field.key in keys]


def _comment(text: str | None) -> str | None:
    value = (text or "").strip()
    if not value:
        return None
    if len(value) > settings.COMMENT_MAX_LEN:
        raise AccessCommentLength()
    return value


def _state_dto(
    collective_id: UUID,
    policies: Sequence[Policy],
    found: Standing,
    filled: Collection[str],
) -> ConsentStateDTO:
    latest = policies[0] if policies else None
    return ConsentStateDTO(
        collective_id=collective_id,
        policy=policy_dto(latest) if latest else None,
        state=found.state,
        consented_versions=sorted(policy.version for policy in found.valid),
        given_at=found.given_at,
        empty_fields=access_fields(
            [key for key in latest.fields if key not in filled] if latest else []
        ),
    )


class CollectivePolicyService(BaseService[ConsentUOW]):
    """The leader of a confirmed collective publishes versions of a policy: the
    fields it processes, with an optional comment. A member agrees to a version,
    and the consent holds for the leader as a role until the member revokes it."""

    @property
    def _personal_data(self) -> PersonalDataService:
        return PersonalDataService(self.uow)

    @required_transaction
    async def _policies(self, collective_id: UUID) -> list[Policy]:
        return [
            Policy.of(policy)
            for policy in await self.uow.policies.of_collective(collective_id)
        ]

    @required_transaction
    async def _filled(self, person_id: UUID, keys: Collection[str]) -> set[str]:
        filled = await self.uow.registry_rows.filled(
            person_id, [get_field(key) for key in keys]
        )
        declared = await self.uow.absences.of_person(person_id)
        return filled | (declared & optional_keys() & set(keys))

    async def versions(
        self, collective_id: UUID, viewer: ViewerDTO
    ) -> list[PolicyDTO]:
        if not viewer.is_superuser:
            await self._member_or_lead(viewer, collective_id)
        async with self.uow:
            policies = await self._policies(collective_id)
            return [policy_dto(policy) for policy in policies]

    async def publish(
        self, collective_id: UUID, data: PolicyCreateDTO, viewer: ViewerDTO
    ) -> PolicyDTO:
        keys = _policy_fields(data.fields)
        comment = _comment(data.comment)
        lead = await require_lead(viewer, collective_id)
        members = await memberships(collective_id)
        assert viewer.person_id is not None
        now = datetime.now(UTC)
        name = lead.name or ""
        async with self.uow:
            await self.uow.consents.lock(collective_id)
            current = await self._policies(collective_id)
            if current and (
                set(current[0].fields) == set(keys)
                and current[0].comment == comment
            ):
                raise PolicyUnchanged()
            version = (current[0].version if current else 0) + 1
            text = policy_text(name, version, comment, keys)
            created = Policy.of(
                await self.uow.policies.create(
                    {
                        "collective_id": collective_id,
                        "collective_name": name,
                        "version": version,
                        "comment": comment,
                        "text": text,
                        "text_hash": text_hash(text),
                        "author_person_id": viewer.person_id,
                        "author_user_id": viewer.user_id,
                    },
                    keys,
                )
            )
            await self._announce(created, set(members) - {viewer.person_id}, now)
            dto = policy_dto(created)
            await self.uow.commit()
        await live.publish(members, live.LiveEvent(live.LiveTopic.TODO))
        return dto

    @required_transaction
    async def _announce(
        self, policy: Policy, subjects: Collection[UUID], now: datetime
    ) -> None:
        known = [person.id for person in await self.uow.persons.by_ids(subjects)]
        verb = "опубликовал" if policy.version == 1 else "обновил"
        body = (
            f"Руководитель коллектива «{policy.collective_name}» {verb} политику "
            f"доступа к данным участников (версия {policy.version}): "
            f"{labels(policy.fields)}. "
            "Подтвердите её в списке «Что сделать», если согласны."
        )
        await self._personal_data._tell_many(  # pyright: ignore[reportPrivateUsage]  # composed in this transaction
            [
                (
                    person_id,
                    "Политика доступа к данным коллектива",
                    body,
                    {
                        "kind": "collective_policy",
                        "collective_id": str(policy.collective_id),
                        "policy_id": str(policy.id),
                    },
                )
                for person_id in sorted(known)
            ],
            now,
        )

    async def state(self, collective_id: UUID, viewer: ViewerDTO) -> ConsentStateDTO:
        """The latest version as the member sees it, and where they stand."""
        activated_at = await self._membership(viewer, collective_id)
        assert viewer.person_id is not None
        async with self.uow:
            policies = await self._policies(collective_id)
            if not policies:
                raise PolicyNotFound()
            rows = await self.uow.consents.of_subjects(
                [collective_id], [viewer.person_id]
            )
            found = standing(policies, rows, activated_at)
            filled = await self._filled(viewer.person_id, policies[0].fields)
            return _state_dto(collective_id, policies, found, filled)

    async def consent(
        self,
        collective_id: UUID,
        data: ConsentCreateDTO,
        viewer: ViewerDTO,
        user_agent: str | None,
    ) -> ConsentStateDTO:
        activated_at = await self._membership(viewer, collective_id)
        assert viewer.person_id is not None
        now = datetime.now(UTC)
        async with self.uow:
            await self.uow.consents.lock(collective_id)
            policies = await self._policies(collective_id)
            if not policies or data.policy_id not in {p.id for p in policies}:
                raise PolicyNotFound()
            latest = policies[0]
            if data.policy_id != latest.id:
                raise PolicyOutdated()
            if data.text_hash.lower() != latest.text_hash:
                raise PolicyTextMismatch()
            rows = await self.uow.consents.of_subjects(
                [collective_id], [viewer.person_id]
            )
            found = standing(policies, rows, activated_at)
            if found.state != ConsentState.CURRENT:
                if await link_cooldown_left(
                    self.uow.account_history, viewer.person_id, now
                ):
                    raise ConsentCooldown()
                await self.uow.consents.record(
                    {
                        "collective_id": collective_id,
                        "policy_id": latest.id,
                        "subject_person_id": viewer.person_id,
                        "action": ConsentAction.GIVEN.value,
                        "text_hash": latest.text_hash,
                        "user_agent": (user_agent or "")[:USER_AGENT_MAX],
                        "actor_user_id": viewer.user_id,
                    }
                )
                rows = await self.uow.consents.of_subjects(
                    [collective_id], [viewer.person_id]
                )
                found = standing(policies, rows, activated_at)
            filled = await self._filled(viewer.person_id, latest.fields)
            dto = _state_dto(collective_id, policies, found, filled)
            await self.uow.commit()
        await live.publish([viewer.person_id], live.LiveEvent(live.LiveTopic.TODO))
        return dto

    async def latest(self, collective_id: UUID) -> PolicyDTO | None:
        """The version in force, for anyone who considers joining."""
        async with self.uow:
            policies = await self._policies(collective_id)
            return policy_dto(policies[0]) if policies else None

    async def consent_on_joining(
        self,
        collective_id: UUID,
        person_id: UUID,
        user_id: UUID,
        user_agent: str | None,
        agreed_at: datetime,
        activated_at: datetime,
    ) -> UUID | None:
        """The agreement a candidate gave before joining, recorded now that they
        are a member, for the version that was in force when they agreed."""
        now = datetime.now(UTC)
        async with self.uow:
            await self.uow.consents.lock(collective_id)
            policies = await self._policies(collective_id)
            agreed = next(
                (policy for policy in policies if policy.created_at <= agreed_at),
                None,
            )
            if agreed is None:
                return None
            rows = await self.uow.consents.of_subjects([collective_id], [person_id])
            if agreed in standing(policies, rows, activated_at).valid:
                return agreed.id
            if await link_cooldown_left(self.uow.account_history, person_id, now):
                return None
            await self.uow.consents.record(
                {
                    "collective_id": collective_id,
                    "policy_id": agreed.id,
                    "subject_person_id": person_id,
                    "action": ConsentAction.GIVEN.value,
                    "text_hash": agreed.text_hash,
                    "user_agent": (user_agent or "")[:USER_AGENT_MAX],
                    "actor_user_id": user_id,
                }
            )
            await self.uow.commit()
        await live.publish([person_id], live.LiveEvent(live.LiveTopic.TODO))
        return agreed.id

    async def revoke(self, collective_id: UUID, viewer: ViewerDTO) -> ConsentStateDTO:
        """Closes every version at once. It asks nobody: a revocation works even
        when the event service does not answer or the member has left."""
        if viewer.person_id is None:
            raise ConsentNotGiven()
        async with self.uow:
            await self.uow.consents.lock(collective_id)
            policies = await self._policies(collective_id)
            rows = await self.uow.consents.of_subjects(
                [collective_id], [viewer.person_id]
            )
            revoked = max(
                (r.created_at for r in rows if r.action == ConsentAction.REVOKED),
                default=None,
            )
            if not any(
                row.action == ConsentAction.GIVEN
                and (revoked is None or row.created_at > revoked)
                for row in rows
            ):
                raise ConsentNotGiven()
            await self.uow.consents.record(
                {
                    "collective_id": collective_id,
                    "policy_id": None,
                    "subject_person_id": viewer.person_id,
                    "action": ConsentAction.REVOKED.value,
                    "text_hash": None,
                    "user_agent": None,
                    "actor_user_id": viewer.user_id,
                }
            )
            filled = (
                await self._filled(viewer.person_id, policies[0].fields)
                if policies
                else set[str]()
            )
            dto = _state_dto(
                collective_id,
                policies,
                standing(policies, [], None),
                filled,
            )
            await self.uow.commit()
        await live.publish([viewer.person_id], live.LiveEvent(live.LiveTopic.TODO))
        return dto

    async def mine(self, viewer: ViewerDTO) -> list[MyConsentDTO]:
        """Every collective the caller has answered, with their last word to it."""
        if viewer.person_id is None:
            return []
        async with self.uow:
            rows = await self.uow.consents.of_person(viewer.person_id)
            grouped = by_collective(
                await self.uow.policies.of_collectives({r.collective_id for r in rows})
            )
        versions = {
            policy.id: policy for policies in grouped.values() for policy in policies
        }
        result: list[MyConsentDTO] = []
        for collective_id, policies in grouped.items():
            own = [row for row in rows if row.collective_id == collective_id]
            last = own[-1]
            given = [row for row in own if row.action == ConsentAction.GIVEN]
            latest_given = given[-1] if given else None
            policy = (
                versions.get(latest_given.policy_id)
                if latest_given and latest_given.policy_id
                else None
            )
            is_revoked = last.action == ConsentAction.REVOKED
            result.append(
                MyConsentDTO(
                    collective_id=collective_id,
                    collective_name=policies[0].collective_name,
                    version=policy.version if policy else None,
                    given_at=latest_given.created_at if latest_given else None,
                    revoked_at=last.created_at if is_revoked else None,
                    is_revoked=is_revoked,
                )
            )
        return sorted(result, key=lambda item: item.collective_name)

    async def todo(
        self, person_id: UUID, active: Mapping[UUID, datetime]
    ) -> list[ConsentTodoDTO]:
        """What the person has to do for the collectives they actively belong to:
        agree to the latest version, and fill the fields they agreed to and left
        empty. Emptiness is an `EXISTS` per field; nothing is read or journaled."""
        async with self.uow:
            grouped = by_collective(await self.uow.policies.of_collectives(active))
            rows = await self.uow.consents.of_subjects(grouped, [person_id])
            standings = {
                collective_id: standing(
                    policies,
                    [row for row in rows if row.collective_id == collective_id],
                    active[collective_id],
                )
                for collective_id, policies in grouped.items()
            }
            wanted = {
                key
                for collective_id, policies in grouped.items()
                for key in policies[0].fields
                if key in standings[collective_id].covered
            }
            filled = await self._filled(person_id, wanted)
        items: list[ConsentTodoDTO] = []
        for collective_id, policies in grouped.items():
            found = standings[collective_id]
            missing = [
                key
                for key in policies[0].fields
                if key in found.covered and key not in filled
            ]
            if found.state == ConsentState.CURRENT and not missing:
                continue
            items.append(
                ConsentTodoDTO(
                    collective_id=collective_id,
                    policy=policy_dto(policies[0]),
                    state=found.state,
                    missing_fields=access_fields(missing),
                )
            )
        return sorted(items, key=lambda item: item.policy.collective_name)

    async def pending(
        self, collective_id: UUID, members: Mapping[UUID, datetime]
    ) -> tuple[bool, list[tuple[UUID, bool, int]]]:
        """Who of the active members owes the collective a consent to its latest
        version or fields they agreed to: `(person_id, needs_consent, missing)`."""
        async with self.uow:
            grouped = by_collective(
                await self.uow.policies.of_collectives([collective_id])
            )
            policies = grouped.get(collective_id)
            if not policies:
                return False, []
            rows = await self.uow.consents.of_subjects(grouped, list(members))
            result: list[tuple[UUID, bool, int]] = []
            for person_id, activated_at in members.items():
                found = standing(
                    policies,
                    [row for row in rows if row.subject_person_id == person_id],
                    activated_at,
                )
                wanted = [key for key in policies[0].fields if key in found.covered]
                filled = await self._filled(person_id, wanted)
                missing = len([key for key in wanted if key not in filled])
                needs_consent = found.state != ConsentState.CURRENT
                if needs_consent or missing:
                    result.append((person_id, needs_consent, missing))
        return True, result

    async def _membership(
        self, viewer: ViewerDTO, collective_id: UUID
    ) -> datetime | None:
        if viewer.person_id is None:
            raise NotCollectiveMember()
        members = await memberships(collective_id)
        if viewer.person_id not in members:
            raise NotCollectiveMember()
        return members[viewer.person_id]

    async def _member_or_lead(self, viewer: ViewerDTO, collective_id: UUID) -> None:
        if viewer.person_id is None:
            raise NotCollectiveMember()
        members = await memberships(collective_id)
        if viewer.person_id in members:
            return
        await require_lead(viewer, collective_id)
