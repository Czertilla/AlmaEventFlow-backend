import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Row

from core.dto.base import dto_from_orm
from event.dto.collective_settings import (
    JoinedMemberDTO,
    MemberSortDTO,
    RoleDuplicates,
    RosterQueryDTO,
    RosterRowDTO,
    SortKey,
    WithoutRole,
    parse,
)
from event.dto.member_profile import MemberPersonDTO
from event.dto.role import RoleDTO
from event.dto.roster import MemberPageQueryDTO, RosterOrder
from event.exc.settings import RosterCursorInvalidException
from event.repository.roster import RosterRepo, order_names
from event.repository.settings import CollectiveSettingsRepo
from event.repository.view import ViewRepo


@dataclass(frozen=True, slots=True)
class RosterPage:
    found: Sequence[Row[Any]]
    rows: list[RosterRowDTO]
    roles: list[RoleDTO]
    next_cursor: list[str] | None


def role_ranks(spec: MemberSortDTO, role_ids: Sequence[UUID]) -> dict[UUID, int]:
    """The place of every counted role: the leader's order first, the rest by name."""
    known = [r for r in spec.role_order if r in role_ids]
    ordered = known + [r for r in role_ids if r not in known]
    counted = [r for r in ordered if r not in spec.exclude_roles]
    return {role_id: index for index, role_id in enumerate(counted)}


def dump_sort(spec: MemberSortDTO) -> dict[str, Any]:
    return {
        "keys": [key.value for key in spec.keys],
        "role_order": [str(r) for r in spec.role_order],
        "exclude_roles": [str(r) for r in spec.exclude_roles],
        "duplicates": spec.duplicates.value,
        "without_role": spec.without_role.value,
        "reset_on_return": spec.reset_on_return,
    }


def fingerprint(spec: MemberSortDTO, by_rate: bool = False) -> str:
    dumped = dump_sort(spec)
    if by_rate:
        dumped["by_rate"] = True
    raw = json.dumps(dumped, sort_keys=True).encode()
    return hashlib.sha256(raw).hexdigest()[:16]


def _cursor_text(value: Any) -> str:
    return value.isoformat() if isinstance(value, datetime) else str(value)


CURSOR_TYPES: dict[str, Any] = {
    "former": int,
    "rank": int,
    "rate_key": int,
    "past_key": int,
    "name_key": str,
    "joined_at": datetime.fromisoformat,
    "id": UUID,
}


def cursor_values(
    cursor: Sequence[str], mark: str, names: Sequence[str]
) -> list[Any]:
    """The cursor names the order it was made in; a changed order starts over."""
    if len(cursor) != len(names) + 1 or cursor[0] != mark:
        raise RosterCursorInvalidException()
    try:
        return [CURSOR_TYPES[n](v) for n, v in zip(names, cursor[1:], strict=True)]
    except ValueError as exc:
        raise RosterCursorInvalidException() from exc


def personal_spec(order: RosterOrder, role_order: Sequence[UUID]) -> MemberSortDTO:
    """A reader's own order, the same for everyone who asks for it."""
    if order is RosterOrder.ROLES:
        return MemberSortDTO(
            keys=[SortKey.ROLE, SortKey.NAME],
            role_order=list(dict.fromkeys(role_order)),
        )
    return MemberSortDTO(keys=[SortKey.NAME])


def one_row_per_member(spec: MemberSortDTO) -> MemberSortDTO:
    without = WithoutRole.LAST if spec.without_role is WithoutRole.HIDDEN else None
    return replace(
        spec,
        duplicates=RoleDuplicates.FIRST,
        without_role=without or spec.without_role,
    )


def roster_query(members: MemberPageQueryDTO) -> RosterQueryDTO:
    return RosterQueryDTO(
        limit=members.limit,
        cursor=members.cursor,
        search=members.search,
        member_ids=members.member_ids,
        include_inactive=members.is_active is not True,
        only_inactive=members.is_active is False,
        role_ids=members.role_ids,
        not_declared_to=members.not_declared_to,
    )


async def spec_for(
    settings: CollectiveSettingsRepo, collective_id: UUID, members: MemberPageQueryDTO
) -> MemberSortDTO:
    if members.order is RosterOrder.COLLECTIVE:
        return await collective_spec(settings, collective_id)
    return personal_spec(members.order, members.role_order)


async def collective_spec(
    settings: CollectiveSettingsRepo, collective_id: UUID
) -> MemberSortDTO:
    row = await settings.of(collective_id)
    return parse(row.data if row is not None else {}).member_sort


async def read_roster(
    roster: RosterRepo,
    view: ViewRepo,
    collective_id: UUID,
    spec: MemberSortDTO,
    query: RosterQueryDTO,
) -> RosterPage:
    """A page of a collective's members in ``spec``'s order, keyset-paged."""
    roles = await view.roles_of_collective(collective_id)
    ranks = role_ranks(spec, [role.id for role in roles])
    by_rate = query.period is not None and query.period.by_rate
    mark = fingerprint(spec, by_rate)
    names = order_names(spec, by_rate)
    after = None if query.cursor is None else cursor_values(query.cursor, mark, names)
    found = await roster.ordered(collective_id, spec, ranks, query, after)
    page = found[: query.limit]
    held = await view.roles_of_members({r.id for r in page})
    rows = [
        RosterRowDTO(
            member=JoinedMemberDTO(
                id=r.id,
                person=MemberPersonDTO(
                    id=r.person_id,
                    surname=r.surname,
                    name=r.name,
                    patronymic=r.patronymic,
                ),
                is_active=r.is_active,
                roles=held.get(r.id, []),
                joined_at=r.joined_at,
            ),
            role_id=r.role_id,
        )
        for r in page
    ]
    next_cursor = (
        [mark, *(_cursor_text(getattr(page[-1], name)) for name in names)]
        if len(found) > query.limit
        else None
    )
    return RosterPage(
        found=page,
        rows=rows,
        roles=[dto_from_orm(role, RoleDTO) for role in roles],
        next_cursor=next_cursor,
    )
