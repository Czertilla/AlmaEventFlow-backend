from collections.abc import Collection, Sequence
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    ColumnElement,
    Row,
    and_,
    exists,
    func,
    insert,
    or_,
    select,
    true,
    update,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import aliased

from core.database.sqlalchemy.core import SQLAlchemyRepository
from core.dto.pagination import PageParams
from event.dto.onboarding import (
    CollectiveDirectoryFilterDTO,
    OnboardingFilterDTO,
    PolicyConsentDTO,
)
from event.enum.onboarding import (
    OPEN,
    DirectoryOrder,
    OnboardingEntryKind,
    OnboardingSide,
    OnboardingStatus,
)
from event.models.collective import CollectiveORM
from event.models.member import MemberORM
from event.models.onboarding import (
    CollectiveIntakeORM,
    OnboardingEntryORM,
    OnboardingORM,
    OnboardingReportORM,
    PersonIntakeORM,
)
from event.models.organization import OrganizationORM
from event.models.person import PersonORM

Model = OnboardingORM
OPEN_VALUES = [status.value for status in OPEN]
CLOCK = func.clock_timestamp()


def _days(days: int) -> timedelta:
    return timedelta(days=days)


def is_open() -> ColumnElement[bool]:
    return Model.status.in_(OPEN_VALUES)


class OnboardingRepo(SQLAlchemyRepository[Model]):
    model = Model

    async def expire_due(self) -> list[Row[Any]]:
        """Closes the open onboardings whose time ran out and returns them."""
        stmt = (
            update(Model)
            .where(is_open(), Model.expires_at < CLOCK)
            .values(
                status=OnboardingStatus.EXPIRED.value,
                closed_at=CLOCK,
                edited_at=CLOCK,
            )
            .returning(Model.id, Model.collective_id, Model.person_id)
        )
        rows = list((await self.execute(stmt)).all())
        for row in rows:
            await self.add_entry(
                row.id,
                row.collective_id,
                row.person_id,
                OnboardingEntryKind.EXPIRE,
                OnboardingSide.SYSTEM,
                None,
            )
        return rows

    async def open_for(self, collective_id: UUID, person_id: UUID) -> Model | None:
        stmt = select(Model).where(
            Model.collective_id == collective_id,
            Model.person_id == person_id,
            is_open(),
        )
        return (await self.execute(stmt)).scalar_one_or_none()

    async def for_update(self, onboarding_id: UUID) -> Model | None:
        stmt = select(Model).where(Model.id == onboarding_id).with_for_update()
        return (await self.execute(stmt)).scalar_one_or_none()

    async def open(
        self,
        collective_id: UUID,
        person_id: UUID,
        side: OnboardingSide,
        by: UUID,
        ttl_days: int,
    ) -> Model:
        status = (
            OnboardingStatus.REQUESTED
            if side == OnboardingSide.CANDIDATE
            else OnboardingStatus.INVITED
        )
        stmt = (
            insert(Model)
            .values(
                id=uuid4(),
                collective_id=collective_id,
                person_id=person_id,
                status=status.value,
                opened_by=side.value,
                opened_by_person_id=by,
                expires_at=CLOCK + _days(ttl_days),
                created_at=CLOCK,
            )
            .returning(Model)
        )
        return (await self.execute(stmt)).scalar_one()

    async def close(
        self, onboarding_id: UUID, status: OnboardingStatus, member_id: UUID | None
    ) -> Model:
        stmt = (
            update(Model)
            .where(Model.id == onboarding_id)
            .values(
                status=status.value,
                closed_at=CLOCK,
                edited_at=CLOCK,
                member_id=member_id,
            )
            .returning(Model)
            .execution_options(populate_existing=True)
        )
        return (await self.execute(stmt)).scalar_one()

    async def touch(self, onboarding_id: UUID) -> Model:
        stmt = (
            update(Model)
            .where(Model.id == onboarding_id)
            .values(edited_at=CLOCK)
            .returning(Model)
            .execution_options(populate_existing=True)
        )
        return (await self.execute(stmt)).scalar_one()

    async def add_entry(
        self,
        onboarding_id: UUID,
        collective_id: UUID,
        person_id: UUID,
        kind: OnboardingEntryKind,
        side: OnboardingSide,
        author: UUID | None,
        body: str | None = None,
        consent: PolicyConsentDTO | None = None,
    ) -> None:
        await self.execute(
            insert(OnboardingEntryORM).values(
                id=uuid4(),
                onboarding_id=onboarding_id,
                collective_id=collective_id,
                person_id=person_id,
                kind=kind.value,
                author_side=side.value,
                author_person_id=author,
                body=body,
                consent=consent is not None,
                user_id=consent.user_id if consent else None,
                user_agent=(consent.user_agent or "")[:512] or None
                if consent
                else None,
            )
        )

    async def consent_entry(self, onboarding_id: UUID) -> OnboardingEntryORM | None:
        """The decision with which the candidate agreed to the policy."""
        stmt = (
            select(OnboardingEntryORM)
            .where(
                OnboardingEntryORM.onboarding_id == onboarding_id,
                OnboardingEntryORM.consent.is_(True),
            )
            .order_by(OnboardingEntryORM.created_at.desc())
            .limit(1)
        )
        return (await self.execute(stmt)).scalar_one_or_none()

    async def entries(self, onboarding_id: UUID) -> list[OnboardingEntryORM]:
        stmt = (
            select(OnboardingEntryORM)
            .where(OnboardingEntryORM.onboarding_id == onboarding_id)
            .order_by(OnboardingEntryORM.created_at, OnboardingEntryORM.id)
        )
        return list((await self.execute(stmt)).scalars().all())

    async def last_entries(
        self, onboarding_ids: Collection[UUID]
    ) -> dict[UUID, OnboardingEntryORM]:
        if not onboarding_ids:
            return {}
        stmt = (
            select(OnboardingEntryORM)
            .where(OnboardingEntryORM.onboarding_id.in_(list(onboarding_ids)))
            .distinct(OnboardingEntryORM.onboarding_id)
            .order_by(
                OnboardingEntryORM.onboarding_id,
                OnboardingEntryORM.created_at.desc(),
                OnboardingEntryORM.id.desc(),
            )
        )
        rows = (await self.execute(stmt)).scalars().all()
        return {row.onboarding_id: row for row in rows}

    async def written_since(self, onboarding_id: UUID, author: UUID, hours: int) -> int:
        stmt = select(func.count()).where(
            OnboardingEntryORM.onboarding_id == onboarding_id,
            OnboardingEntryORM.author_person_id == author,
            OnboardingEntryORM.kind == OnboardingEntryKind.MESSAGE.value,
            OnboardingEntryORM.created_at > CLOCK - timedelta(hours=hours),
        )
        return (await self.execute(stmt)).scalar_one()

    async def cooldown_until(
        self, collective_id: UUID, person_id: UUID, opener: OnboardingSide, days: int
    ) -> datetime | None:
        """Until when the side may not open the pair again: its last onboarding
        was declined or withdrawn not long ago."""
        until = func.max(Model.closed_at) + _days(days)
        stmt = select(until).where(
            Model.collective_id == collective_id,
            Model.person_id == person_id,
            Model.opened_by == opener.value,
            Model.status.in_(
                [OnboardingStatus.DECLINED.value, OnboardingStatus.WITHDRAWN.value]
            ),
        )
        found = (await self.execute(stmt)).scalar_one_or_none()
        if found is None:
            return None
        still = (await self.execute(select(found > CLOCK))).scalar_one()
        return found if still else None

    async def opened_since(
        self,
        *,
        side: OnboardingSide,
        person_id: UUID | None = None,
        collective_id: UUID | None = None,
        hours: int = 24,
    ) -> int:
        stmt = select(func.count()).where(
            Model.opened_by == side.value,
            Model.created_at > CLOCK - timedelta(hours=hours),
        )
        if person_id is not None:
            stmt = stmt.where(Model.person_id == person_id)
        if collective_id is not None:
            stmt = stmt.where(Model.collective_id == collective_id)
        return (await self.execute(stmt)).scalar_one()

    async def membership(
        self, collective_id: UUID, person_id: UUID
    ) -> MemberORM | None:
        stmt = select(MemberORM).where(
            MemberORM.collective_id == collective_id, MemberORM.person_id == person_id
        )
        return (await self.execute(stmt)).scalar_one_or_none()

    async def ensure_member(self, collective_id: UUID, person_id: UUID) -> UUID:
        """The member of the person, made when there is none: a repeated
        acceptance never makes a second one."""
        stmt = (
            pg_insert(MemberORM)
            .values(
                id=uuid4(),
                collective_id=collective_id,
                person_id=person_id,
                is_active=True,
                created_at=CLOCK,
            )
            .on_conflict_do_nothing(index_elements=["person_id", "collective_id"])
            .returning(MemberORM.id)
        )
        made = (await self.execute(stmt)).scalar_one_or_none()
        if made is not None:
            return made
        member = await self.membership(collective_id, person_id)
        assert member is not None
        return member.id

    async def collective(self, collective_id: UUID) -> CollectiveORM | None:
        return await self.session.get(CollectiveORM, collective_id)

    async def person(self, person_id: UUID) -> PersonORM | None:
        return await self.session.get(PersonORM, person_id)

    async def persons(self, person_ids: Collection[UUID]) -> dict[UUID, PersonORM]:
        if not person_ids:
            return {}
        stmt = select(PersonORM).where(PersonORM.id.in_(list(person_ids)))
        return {row.id: row for row in (await self.execute(stmt)).scalars().all()}

    async def collective_names(self, ids: Collection[UUID]) -> dict[UUID, str]:
        if not ids:
            return {}
        stmt = select(OrganizationORM.id, OrganizationORM.name).where(
            OrganizationORM.id.in_(list(ids))
        )
        return {row.id: row.name for row in (await self.execute(stmt)).all()}

    async def led_by(self, person_id: UUID) -> list[UUID]:
        stmt = select(CollectiveORM.id).where(CollectiveORM.principal_id == person_id)
        return list((await self.execute(stmt)).scalars().all())

    async def search(
        self,
        filter: OnboardingFilterDTO,
        page: PageParams,
        *,
        viewer: UUID | None,
        unrestricted: bool,
    ) -> tuple[list[Model], int]:
        clauses: list[ColumnElement[bool]] = []
        if not unrestricted:
            if viewer is None:
                return [], 0
            led = select(CollectiveORM.id).where(CollectiveORM.principal_id == viewer)
            match filter.side:
                case OnboardingSide.CANDIDATE:
                    clauses.append(Model.person_id == viewer)
                case OnboardingSide.LEADER:
                    clauses.append(Model.collective_id.in_(led))
                case _:
                    clauses.append(
                        or_(Model.person_id == viewer, Model.collective_id.in_(led))
                    )
        if filter.status:
            clauses.append(Model.status.in_([s.value for s in filter.status]))
        if filter.collective_id is not None:
            clauses.append(Model.collective_id == filter.collective_id)
        if filter.person_id is not None:
            clauses.append(Model.person_id == filter.person_id)
        where = and_(true(), *clauses)
        total = (
            await self.execute(select(func.count()).select_from(Model).where(where))
        ).scalar_one()
        stmt = (
            select(Model)
            .where(where)
            .order_by(func.coalesce(Model.edited_at, Model.created_at).desc(), Model.id)
            .offset(page.offset)
            .limit(page.limit)
        )
        return list((await self.execute(stmt)).scalars().all()), total

    async def awaiting(self, person_id: UUID) -> list[Model]:
        """Open onboardings that wait for the person's answer: an invitation to
        them, a request to a collective they lead."""
        led = select(CollectiveORM.id).where(CollectiveORM.principal_id == person_id)
        stmt = (
            select(Model)
            .where(
                or_(
                    and_(
                        Model.person_id == person_id,
                        Model.status == OnboardingStatus.INVITED.value,
                    ),
                    and_(
                        Model.collective_id.in_(led),
                        Model.status == OnboardingStatus.REQUESTED.value,
                    ),
                ),
                Model.expires_at > CLOCK,
            )
            .order_by(Model.created_at, Model.id)
        )
        return list((await self.execute(stmt)).scalars().all())

    async def add_report(
        self,
        onboarding: Model,
        reporter: UUID,
        side: OnboardingSide,
        reason: str,
    ) -> bool:
        stmt = (
            pg_insert(OnboardingReportORM)
            .values(
                id=uuid4(),
                onboarding_id=onboarding.id,
                collective_id=onboarding.collective_id,
                person_id=onboarding.person_id,
                reporter_person_id=reporter,
                reporter_side=side.value,
                reason=reason,
            )
            .on_conflict_do_nothing(
                index_elements=["onboarding_id", "reporter_person_id"]
            )
            .returning(OnboardingReportORM.id)
        )
        return (await self.execute(stmt)).scalar_one_or_none() is not None

    async def reports(
        self, page: PageParams
    ) -> tuple[list[tuple[OnboardingReportORM, str | None]], int]:
        total = (
            await self.execute(select(func.count()).select_from(OnboardingReportORM))
        ).scalar_one()
        stmt = (
            select(OnboardingReportORM, OrganizationORM.name)
            .outerjoin(
                OrganizationORM, OrganizationORM.id == OnboardingReportORM.collective_id
            )
            .order_by(OnboardingReportORM.created_at.desc(), OnboardingReportORM.id)
            .offset(page.offset)
            .limit(page.limit)
        )
        rows = (await self.execute(stmt)).all()
        return [(row[0], row[1]) for row in rows], total

    async def collective_closed(self, collective_id: UUID) -> bool:
        stmt = select(CollectiveIntakeORM.is_closed).where(
            CollectiveIntakeORM.collective_id == collective_id
        )
        return bool((await self.execute(stmt)).scalar_one_or_none())

    async def set_collective_closed(self, collective_id: UUID, closed: bool) -> None:
        stmt = pg_insert(CollectiveIntakeORM).values(
            collective_id=collective_id, is_closed=closed, edited_at=CLOCK
        )
        await self.execute(
            stmt.on_conflict_do_update(
                index_elements=["collective_id"],
                set_={"is_closed": closed, "edited_at": CLOCK},
            )
        )

    async def blocks_invites(self, person_id: UUID) -> bool:
        stmt = select(PersonIntakeORM.blocks_invites).where(
            PersonIntakeORM.person_id == person_id
        )
        return bool((await self.execute(stmt)).scalar_one_or_none())

    async def set_blocks_invites(self, person_id: UUID, blocks: bool) -> None:
        stmt = pg_insert(PersonIntakeORM).values(
            person_id=person_id, blocks_invites=blocks, edited_at=CLOCK
        )
        await self.execute(
            stmt.on_conflict_do_update(
                index_elements=["person_id"],
                set_={"blocks_invites": blocks, "edited_at": CLOCK},
            )
        )


University = aliased(OrganizationORM)


class DirectoryRepo(SQLAlchemyRepository[CollectiveORM]):
    """The collectives anyone signed in may look for and ask to join."""

    model = CollectiveORM

    async def search(
        self,
        filter: CollectiveDirectoryFilterDTO,
        page: PageParams,
        ids: Sequence[UUID] | None = None,
        *,
        viewer: UUID | None = None,
    ) -> tuple[list[Row[Any]], int]:
        clauses: list[ColumnElement[bool]] = []
        if ids is not None:
            clauses.append(CollectiveORM.id.in_(list(ids)))
        if filter.search:
            clauses.append(CollectiveORM.name.ilike(f"%{filter.search.strip()}%"))
        if filter.university_id is not None:
            clauses.append(CollectiveORM.university_id == filter.university_id)
        if filter.is_verified is not None:
            clauses.append(CollectiveORM.is_verified.is_(filter.is_verified))
        closed = exists().where(
            CollectiveIntakeORM.collective_id == CollectiveORM.id,
            CollectiveIntakeORM.is_closed,
        )
        if filter.is_open is not None:
            clauses.append(~closed if filter.is_open else closed)
        if filter.joined is not None:
            mine = or_(
                (CollectiveORM.principal_id == viewer).is_(true()),
                exists().where(
                    MemberORM.collective_id == CollectiveORM.id,
                    MemberORM.person_id == viewer,
                    MemberORM.is_active,
                ),
            )
            clauses.append(mine if filter.joined else ~mine)
        where = and_(true(), *clauses)
        total = (
            await self.execute(
                select(func.count()).select_from(CollectiveORM).where(where)
            )
        ).scalar_one()
        members = (
            select(func.count())
            .where(MemberORM.collective_id == CollectiveORM.id, MemberORM.is_active)
            .scalar_subquery()
        )
        key = {
            DirectoryOrder.NAME: CollectiveORM.name.asc(),
            DirectoryOrder.NAME_DESC: CollectiveORM.name.desc(),
            DirectoryOrder.MEMBERS: members.asc(),
            DirectoryOrder.MEMBERS_DESC: members.desc(),
        }[filter.order_by]
        stmt = (
            select(
                CollectiveORM.id,
                CollectiveORM.name,
                CollectiveORM.university_id,
                University.name.label("university_name"),
                CollectiveORM.is_verified,
                CollectiveORM.principal_id,
                members.label("member_count"),
                closed.label("is_closed"),
            )
            .outerjoin(University, University.id == CollectiveORM.university_id)
            .where(where)
            .order_by(key, CollectiveORM.name, CollectiveORM.id)
            .offset(page.offset)
            .limit(page.limit)
        )
        return list((await self.execute(stmt)).all()), total

    async def memberships(
        self, person_id: UUID, collective_ids: Collection[UUID]
    ) -> dict[UUID, bool]:
        """The person's members among the collectives: id → is active."""
        if not collective_ids:
            return {}
        stmt = select(MemberORM.collective_id, MemberORM.is_active).where(
            MemberORM.person_id == person_id,
            MemberORM.collective_id.in_(list(collective_ids)),
        )
        return {row[0]: row[1] for row in (await self.execute(stmt)).all()}

    async def open_onboardings(
        self, person_id: UUID, collective_ids: Collection[UUID]
    ) -> dict[UUID, OnboardingORM]:
        if not collective_ids:
            return {}
        stmt = select(OnboardingORM).where(
            OnboardingORM.person_id == person_id,
            OnboardingORM.collective_id.in_(list(collective_ids)),
            OnboardingORM.status.in_(OPEN_VALUES),
            OnboardingORM.expires_at > CLOCK,
        )
        rows = (await self.execute(stmt)).scalars().all()
        return {row.collective_id: row for row in rows}

    async def cooldowns(
        self, person_id: UUID, collective_ids: Collection[UUID], days: int
    ) -> dict[UUID, datetime]:
        """Until when the person may not ask the collectives again."""
        if not collective_ids:
            return {}
        until = func.max(OnboardingORM.closed_at) + _days(days)
        stmt = (
            select(OnboardingORM.collective_id, until)
            .where(
                OnboardingORM.person_id == person_id,
                OnboardingORM.collective_id.in_(list(collective_ids)),
                OnboardingORM.opened_by == OnboardingSide.CANDIDATE.value,
                OnboardingORM.status.in_(
                    [OnboardingStatus.DECLINED.value, OnboardingStatus.WITHDRAWN.value]
                ),
            )
            .group_by(OnboardingORM.collective_id)
            .having(until > CLOCK)
        )
        return {row[0]: row[1] for row in (await self.execute(stmt)).all()}
