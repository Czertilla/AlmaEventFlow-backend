from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from profile.dto.access import ViewerDTO
from profile.dto.access_request import CollectiveLeadDTO
from profile.enum.consent import ConsentAction, ConsentState
from profile.exc.access_request import (
    CollectiveNotVerified,
    EventServiceUnavailable,
    NotCollectivePrincipal,
)
from profile.exc.event import EventUnavailableError
from profile.models.consent import CollectivePolicyORM
from profile.registry import all_fields, get_field
from profile.repository.consent import ConsentRow
from profile.utils.event import collective_memberships, collective_principal
from uuid import UUID


@dataclass(frozen=True, slots=True)
class Policy:
    """A version of a collective's policy, detached from the session."""

    id: UUID
    collective_id: UUID
    collective_name: str
    version: int
    purpose: str
    comment: str | None
    text: str
    text_hash: str
    fields: tuple[str, ...]
    created_at: datetime

    @classmethod
    def of(cls, policy: CollectivePolicyORM) -> "Policy":
        return cls(
            id=policy.id,
            collective_id=policy.collective_id,
            collective_name=policy.collective_name,
            version=policy.version,
            purpose=policy.purpose,
            comment=policy.comment,
            text=policy.text,
            text_hash=policy.text_hash,
            fields=ordered(field.field_key for field in policy.fields),
            created_at=policy.created_at,
        )


@dataclass(frozen=True, slots=True)
class Standing:
    """What a member's consents to a collective are worth now."""

    state: ConsentState
    valid: tuple[Policy, ...]
    covered: frozenset[str]
    given_at: datetime | None

    def covering(self, key: str) -> Policy | None:
        """The latest valid version that names the field."""
        return next((policy for policy in self.valid if key in policy.fields), None)


def ordered(keys: Iterable[str]) -> tuple[str, ...]:
    wanted = set(keys)
    return tuple(field.key for field in all_fields() if field.key in wanted)


def labels(keys: Collection[str]) -> str:
    return ", ".join(get_field(key).label for key in ordered(keys))


def policy_text(
    collective_name: str,
    version: int,
    purpose: str,
    comment: str | None,
    keys: Collection[str],
) -> str:
    """What a member agrees to. Rendered once, when the version is published, and
    kept with it: the hash a member confirms is the hash of this text."""
    lines = [
        f"Политика доступа к данным участников коллектива «{collective_name}», "
        f"версия {version}.",
        f"Руководитель коллектива «{collective_name}» (тот, кто занимает эту роль "
        "сейчас или займёт её позже) получает доступ к следующим данным участника: "
        f"{labels(keys)}.",
        f"Цель: {purpose}",
    ]
    if comment:
        lines.append(f"Комментарий руководителя: {comment}")
    lines.append(
        "Согласие бессрочно и действует, пока вы состоите в коллективе. Отозвать его "
        "можно в любой момент; на членство в коллективе это не влияет."
    )
    return "\n".join(lines)


def text_hash(text: str) -> str:
    return sha256(text.encode()).hexdigest()


def standing(
    policies: Sequence[Policy],
    rows: Sequence[ConsentRow],
    activated_at: datetime | None,
) -> Standing:
    """The one rule of validity. A consent to a version counts when it was given
    no earlier than the membership became active last (a member who left and came
    back agrees again) and no revocation followed it; a revocation closes every
    version of the collective. `policies` go latest first, `rows` in the order
    they were written, all of one person and collective."""
    revoked = max(
        (row.created_at for row in rows if row.action == ConsentAction.REVOKED),
        default=None,
    )
    given = {
        row.policy_id: row.created_at
        for row in rows
        if row.action == ConsentAction.GIVEN
        and row.policy_id is not None
        and activated_at is not None
        and row.created_at >= activated_at
        and (revoked is None or row.created_at > revoked)
    }
    valid = tuple(policy for policy in policies if policy.id in given)
    covered = frozenset(key for policy in valid for key in policy.fields)
    if not policies or not valid:
        state = ConsentState.CONSENT_MISSING
    elif valid[0].id == policies[0].id:
        state = ConsentState.CURRENT
    else:
        state = ConsentState.CONSENT_OUTDATED
    return Standing(
        state=state,
        valid=valid,
        covered=covered,
        given_at=max(given.values()) if given else None,
    )


def by_collective(
    policies: Iterable[CollectivePolicyORM],
) -> dict[UUID, list[Policy]]:
    grouped: dict[UUID, list[Policy]] = {}
    for policy in policies:
        grouped.setdefault(policy.collective_id, []).append(Policy.of(policy))
    for versions in grouped.values():
        versions.sort(key=lambda policy: policy.version, reverse=True)
    return grouped


async def require_lead(viewer: ViewerDTO, collective_id: UUID) -> CollectiveLeadDTO:
    """The caller leads the collective now, and the collective is confirmed."""
    if viewer.person_id is None:
        raise NotCollectivePrincipal()
    try:
        lead = await collective_principal(viewer.person_id, collective_id)
    except EventUnavailableError:
        raise EventServiceUnavailable() from None
    if not lead.is_principal:
        raise NotCollectivePrincipal()
    if not lead.is_verified:
        raise CollectiveNotVerified()
    return lead


async def memberships(collective_id: UUID) -> dict[UUID, datetime | None]:
    try:
        return await collective_memberships(collective_id)
    except EventUnavailableError:
        raise EventServiceUnavailable() from None
