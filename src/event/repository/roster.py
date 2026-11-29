from collections.abc import Mapping, Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import (
    ColumnElement,
    Row,
    case,
    false,
    func,
    literal,
    or_,
    select,
    tuple_,
)

from core.database.sqlalchemy.core import SQLAlchemyRepository
from event.dto.collective_settings import (
    MemberSortDTO,
    RoleDuplicates,
    RosterQueryDTO,
    SortKey,
    WithoutRole,
)
from event.models.member import MemberORM, MemberRoleAssociation
from event.models.person import PersonORM
from event.models.role import RoleORM

BY_KEY = {
    SortKey.ROLE: "rank",
    SortKey.NAME: "name_key",
    SortKey.JOINED_AT: "joined_at",
}


def order_names(spec: MemberSortDTO) -> list[str]:
    """The columns of the order, which are also the values of a cursor."""
    return ["former", *(BY_KEY[key] for key in spec.keys), "id", "rank"]


class RosterRepo(SQLAlchemyRepository[MemberORM]):
    model = MemberORM

    async def ordered(
        self,
        collective_id: UUID,
        spec: MemberSortDTO,
        ranks: Mapping[UUID, int],
        query: RosterQueryDTO,
        after: Sequence[Any] | None,
    ) -> Sequence[Row[Any]]:
        """A page of the roster in the collective's order, ``limit + 1`` rows at most:
        one row per member, or per member and counted role."""
        held_role = MemberRoleAssociation.role_id
        if ranks:
            rank = case(dict(ranks), value=held_role)
            held = select(
                MemberRoleAssociation.member_id, held_role, rank.label("rank")
            ).where(held_role.in_(list(ranks)))
            if spec.duplicates is RoleDuplicates.FIRST:
                held = held.distinct(MemberRoleAssociation.member_id).order_by(
                    MemberRoleAssociation.member_id, rank
                )
        else:
            held = select(
                MemberRoleAssociation.member_id, held_role, literal(0).label("rank")
            ).where(false())
        held_sq = held.subquery("held")
        null_rank = -1 if spec.without_role is WithoutRole.FIRST else len(ranks)
        joined = (
            MemberORM.activated_at if spec.reset_on_return else MemberORM.created_at
        )
        name_key = func.lower(
            func.concat_ws(" ", PersonORM.surname, PersonORM.name, PersonORM.patronymic)
        )
        rows = (
            select(
                MemberORM.id,
                MemberORM.is_active,
                PersonORM.id.label("person_id"),
                PersonORM.surname,
                PersonORM.name,
                PersonORM.patronymic,
                joined.label("joined_at"),
                held_sq.c.role_id,
                func.coalesce(held_sq.c.rank, null_rank).label("rank"),
                case((MemberORM.is_active.is_(True), 0), else_=1).label("former"),
                name_key.label("name_key"),
            )
            .select_from(MemberORM)
            .join(PersonORM, PersonORM.id == MemberORM.person_id)
            .outerjoin(held_sq, held_sq.c.member_id == MemberORM.id)
            .where(MemberORM.collective_id == collective_id)
        )
        if spec.without_role is WithoutRole.HIDDEN:
            rows = rows.where(held_sq.c.role_id.is_not(None))
        if not query.include_inactive:
            rows = rows.where(MemberORM.is_active.is_(True))
        if query.member_ids is not None:
            rows = rows.where(MemberORM.id.in_(query.member_ids))
        if query.search:
            needle = query.search.lower()
            role_named = (
                select(MemberRoleAssociation.member_id)
                .join(RoleORM, RoleORM.id == MemberRoleAssociation.role_id)
                .where(
                    MemberRoleAssociation.member_id == MemberORM.id,
                    func.lower(RoleORM.name).contains(needle, autoescape=True),
                )
                .exists()
            )
            rows = rows.where(
                or_(name_key.contains(needle, autoescape=True), role_named)
            )
        page = rows.subquery("roster")
        order: list[ColumnElement[Any]] = [page.c[name] for name in order_names(spec)]
        stmt = select(page).order_by(*order).limit(query.limit + 1)
        if after is not None:
            stmt = stmt.where(
                tuple_(*order)
                > tuple_(
                    *(
                        literal(value, type_=column.type)
                        for value, column in zip(after, order, strict=True)
                    )
                )
            )
        return (await self.execute(stmt)).all()
