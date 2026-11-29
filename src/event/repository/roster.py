from collections.abc import Mapping, Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import (
    ColumnElement,
    Row,
    and_,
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
    RosterPeriodDTO,
    RosterQueryDTO,
    SortKey,
    WithoutRole,
)
from event.models.attendance import AttendanceORM
from event.models.event import EventORM, EventStatusORM
from event.models.member import MemberORM, MemberRoleAssociation
from event.models.participation import ParticipationORM
from event.models.person import PersonORM
from event.models.role import RoleORM

BY_KEY = {
    SortKey.ROLE: "rank",
    SortKey.NAME: "name_key",
    SortKey.JOINED_AT: "joined_at",
}


RATE_SCALE = 1_000_000


def order_names(spec: MemberSortDTO, by_rate: bool = False) -> list[str]:
    """The columns of the order, which are also the values of a cursor."""
    rated = ["rate_key", "past_key"] if by_rate else []
    return ["former", *rated, *(BY_KEY[key] for key in spec.keys), "id", "rank"]


def _period_counts(collective_id: UUID, period: RosterPeriodDTO) -> Any:
    marked = or_(
        AttendanceORM.edited_at.is_not(None), AttendanceORM.is_verified.is_(True)
    )
    date = EventORM.date
    decided = date <= period.today

    def count(*where: ColumnElement[bool]) -> Any:
        return func.count().filter(and_(*where))

    return (
        select(
            AttendanceORM.member_id,
            count(decided, marked, AttendanceORM.is_attended.is_(True)).label(
                "attended"
            ),
            count(decided, marked, AttendanceORM.is_attended.is_(False)).label(
                "absent"
            ),
            count(date < period.today, ~marked).label("unmarked"),
            count(
                or_(date > period.today, and_(date == period.today, ~marked))
            ).label("upcoming"),
        )
        .select_from(AttendanceORM)
        .join(ParticipationORM, ParticipationORM.id == AttendanceORM.participation_id)
        .join(EventORM, EventORM.id == ParticipationORM.event_id)
        .join(EventStatusORM, EventStatusORM.id == EventORM.status_id)
        .where(
            ParticipationORM.collective_id == collective_id,
            EventStatusORM.name.in_(period.statuses),
            date.between(period.date_from, period.date_to),
        )
        .group_by(AttendanceORM.member_id)
        .subquery("counts")
    )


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
        if query.period is not None:
            counts = _period_counts(collective_id, query.period)
            outcomes = [
                func.coalesce(counts.c[name], 0).label(name)
                for name in ("attended", "absent", "unmarked", "upcoming")
            ]
            past = outcomes[0] + outcomes[1] + outcomes[2]
            rows = (
                rows.add_columns(
                    *outcomes,
                    past.label("past"),
                    (-past).label("past_key"),
                    case(
                        (past > 0, -(outcomes[0] * RATE_SCALE // past)),
                        else_=1,
                    ).label("rate_key"),
                )
                .outerjoin(counts, counts.c.member_id == MemberORM.id)
                .where(
                    or_(MemberORM.is_active.is_(True), counts.c.member_id.is_not(None))
                )
            )
        if spec.without_role is WithoutRole.HIDDEN:
            rows = rows.where(held_sq.c.role_id.is_not(None))
        if not query.include_inactive:
            rows = rows.where(MemberORM.is_active.is_(True))
        if query.only_inactive:
            rows = rows.where(MemberORM.is_active.is_(False))
        if query.role_ids is not None:
            holds = (
                select(MemberRoleAssociation.member_id)
                .where(MemberRoleAssociation.member_id == MemberORM.id)
                .correlate(MemberORM)
            )
            wanted = holds.where(MemberRoleAssociation.role_id.in_(query.role_ids))
            rows = rows.where(
                or_(wanted.exists(), ~holds.exists())
                if query.with_roleless
                else wanted.exists()
            )
        if query.declared_to is not None or query.not_declared_to is not None:
            participation = query.declared_to or query.not_declared_to
            declared = (
                select(AttendanceORM.id)
                .where(
                    AttendanceORM.member_id == MemberORM.id,
                    AttendanceORM.participation_id == participation,
                )
                .correlate(MemberORM)
                .exists()
            )
            rows = rows.where(declared if query.declared_to is not None else ~declared)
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
        by_rate = query.period is not None and query.period.by_rate
        order: list[ColumnElement[Any]] = [
            page.c[name] for name in order_names(spec, by_rate)
        ]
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

    async def counted(
        self, collective_id: UUID, period: RosterPeriodDTO
    ) -> tuple[int, int]:
        """Active members, and those a period's member list holds."""
        counts = _period_counts(collective_id, period)
        stmt = (
            select(
                func.count().filter(MemberORM.is_active.is_(True)),
                func.count(),
            )
            .select_from(MemberORM)
            .outerjoin(counts, counts.c.member_id == MemberORM.id)
            .where(
                MemberORM.collective_id == collective_id,
                or_(MemberORM.is_active.is_(True), counts.c.member_id.is_not(None)),
            )
        )
        active, listed = (await self.execute(stmt)).one()
        return int(active), int(listed)
