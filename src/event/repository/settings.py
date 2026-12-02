from collections.abc import Collection, Mapping, Sequence
from datetime import date as datetime_date
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import case, func, insert, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from core.database.sqlalchemy.core import SQLAlchemyRepository
from event.dto.collective_settings import PresetFilterDTO
from event.models.attendance import AttendanceORM
from event.models.collective import CollectiveORM
from event.models.event import EventORM, EventStatusORM
from event.models.member import MemberORM
from event.models.participation import ParticipationORM
from event.models.settings import (
    CollectiveSettingsORM,
    ReminderLogORM,
    SettingsChangeLogORM,
    SettingsPresetORM,
    StatusTransitionLogORM,
)
from event.repository.view import MARKED


class CollectiveSettingsRepo(SQLAlchemyRepository[CollectiveSettingsORM]):
    model = CollectiveSettingsORM

    async def of(self, collective_id: UUID) -> CollectiveSettingsORM | None:
        return await self.session.get(self.model, collective_id)

    async def of_many(
        self, collective_ids: Collection[UUID]
    ) -> list[CollectiveSettingsORM]:
        if not collective_ids:
            return []
        stmt = select(self.model).where(self.model.collective_id.in_(collective_ids))
        return list((await self.execute(stmt)).scalars().all())

    async def lock(self, collective_id: UUID) -> CollectiveSettingsORM:
        """The row locked until the transaction ends, made empty when there is
        none, so two first writes cannot both insert."""
        await self.execute(
            pg_insert(self.model)
            .values(collective_id=collective_id, data={}, revision=0)
            .on_conflict_do_nothing(index_elements=[self.model.collective_id])
        )
        stmt = (
            select(self.model)
            .where(self.model.collective_id == collective_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return (await self.execute(stmt)).scalar_one()

    async def claim_due(
        self, column: str, now: datetime, limit: int
    ) -> list[CollectiveSettingsORM]:
        due = getattr(self.model, column)
        stmt = (
            select(self.model)
            .where(due.is_not(None), due <= now)
            .order_by(due)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        return list((await self.execute(stmt)).scalars().all())


class SettingsChangeLogRepo(SQLAlchemyRepository[SettingsChangeLogORM]):
    model = SettingsChangeLogORM

    async def page(
        self, collective_id: UUID, before_revision: int | None, limit: int
    ) -> list[SettingsChangeLogORM]:
        """Newest first; `limit + 1` rows tell the caller whether there are more."""
        stmt = select(self.model).where(self.model.collective_id == collective_id)
        if before_revision is not None:
            stmt = stmt.where(self.model.revision < before_revision)
        stmt = stmt.order_by(self.model.revision.desc()).limit(limit + 1)
        return list((await self.execute(stmt)).scalars().all())


class SettingsPresetRepo(SQLAlchemyRepository[SettingsPresetORM]):
    model = SettingsPresetORM

    async def get(self, id: UUID) -> SettingsPresetORM | None:
        return await self.session.get(self.model, id)

    async def count_of(self, author_user_id: UUID) -> int:
        stmt = select(func.count()).where(self.model.author_user_id == author_user_id)
        return int((await self.execute(stmt)).scalar_one())

    async def page(
        self,
        viewer_user_id: UUID,
        filters: PresetFilterDTO,
        offset: int,
        limit: int,
    ) -> tuple[list[SettingsPresetORM], int]:
        where: list[Any] = []
        if filters.search:
            like = f"%{filters.search.strip()}%"
            where.append(
                or_(self.model.title.ilike(like), self.model.description.ilike(like))
            )
        if filters.mine is not None:
            mine = self.model.author_user_id == viewer_user_id
            where.append(mine if filters.mine else ~mine)
        if filters.official is not None:
            where.append(self.model.is_official.is_(filters.official))
        for section in filters.sections:
            where.append(self.model.data.has_key(section))
        total = (
            await self.execute(
                select(func.count()).select_from(self.model).where(*where)
            )
        ).scalar_one()
        own = case((self.model.author_user_id == viewer_user_id, 0), else_=1)
        stmt = (
            select(self.model)
            .where(*where)
            .order_by(own, self.model.created_at.desc(), self.model.id)
            .offset(offset)
            .limit(limit)
        )
        return list((await self.execute(stmt)).scalars().all()), int(total)


class ReminderLogRepo(SQLAlchemyRepository[ReminderLogORM]):
    model = ReminderLogORM

    async def record(self, rows: Sequence[Mapping[str, object]]) -> None:
        if rows:
            await self.session.execute(insert(self.model), list(rows))

    async def last_sent(
        self, collective_id: UUID, kind: str, person_ids: Collection[UUID]
    ) -> dict[tuple[UUID, UUID | None], datetime]:
        if not person_ids:
            return {}
        stmt = (
            select(
                self.model.person_id,
                self.model.target_id,
                func.max(self.model.sent_at),
            )
            .where(
                self.model.collective_id == collective_id,
                self.model.kind == kind,
                self.model.person_id.in_(person_ids),
            )
            .group_by(self.model.person_id, self.model.target_id)
        )
        return {(row[0], row[1]): row[2] for row in (await self.execute(stmt)).all()}

    async def last_manual(
        self, collective_id: UUID, kind: str, target_id: UUID | None
    ) -> datetime | None:
        target = (
            self.model.target_id.is_(None)
            if target_id is None
            else self.model.target_id == target_id
        )
        stmt = select(func.max(self.model.sent_at)).where(
            self.model.collective_id == collective_id,
            self.model.kind == kind,
            self.model.manual.is_(True),
            target,
        )
        return (await self.execute(stmt)).scalar_one()


class StatusTransitionLogRepo(SQLAlchemyRepository[StatusTransitionLogORM]):
    model = StatusTransitionLogORM

    async def already(self, event_id: UUID, from_status: str, to_status: str) -> bool:
        stmt = select(
            select(self.model.id)
            .where(
                self.model.event_id == event_id,
                self.model.from_status == from_status,
                self.model.to_status == to_status,
            )
            .exists()
        )
        return bool((await self.execute(stmt)).scalar_one())

    async def record(
        self,
        event_id: UUID,
        collective_id: UUID,
        from_status: str,
        to_status: str,
        rule: dict[str, Any],
    ) -> None:
        await self.session.execute(
            insert(self.model).values(
                event_id=event_id,
                collective_id=collective_id,
                from_status=from_status,
                to_status=to_status,
                rule=rule,
            )
        )


class AutomationRepo(SQLAlchemyRepository[EventORM]):
    """Read side of the reminders and the status rules."""

    model = EventORM

    async def unmarked(
        self, collective_id: UUID, event_id: UUID | None = None
    ) -> list[tuple[UUID, UUID, str]]:
        """`(person_id, event_id, event name)` of the active members of the
        collective whose place in an active event is not marked."""
        stmt = (
            select(MemberORM.person_id, EventORM.id, EventORM.name)
            .select_from(AttendanceORM)
            .join(
                ParticipationORM, ParticipationORM.id == AttendanceORM.participation_id
            )
            .join(MemberORM, MemberORM.id == AttendanceORM.member_id)
            .join(EventORM, EventORM.id == ParticipationORM.event_id)
            .join(EventStatusORM, EventStatusORM.id == EventORM.status_id)
            .where(
                ParticipationORM.collective_id == collective_id,
                MemberORM.is_active.is_(True),
                EventStatusORM.name == "active",
                ~MARKED,
            )
            .distinct()
        )
        if event_id is not None:
            stmt = stmt.where(EventORM.id == event_id)
        return [(row[0], row[1], row[2]) for row in (await self.execute(stmt)).all()]

    async def unmarked_counts(self, event_ids: Collection[UUID]) -> dict[UUID, int]:
        if not event_ids:
            return {}
        stmt = (
            select(ParticipationORM.event_id, func.count())
            .select_from(AttendanceORM)
            .join(
                ParticipationORM, ParticipationORM.id == AttendanceORM.participation_id
            )
            .where(ParticipationORM.event_id.in_(event_ids), ~MARKED)
            .group_by(ParticipationORM.event_id)
        )
        return {row[0]: row[1] for row in (await self.execute(stmt)).all()}

    async def owned_events(
        self, collective_id: UUID, statuses: Collection[str]
    ) -> list[tuple[UUID, str, datetime_date | None, UUID | None]]:
        """Events in one of `statuses` whose rules are the collective's: it
        organizes them, or, when the organizer is not a collective, it joined
        them first."""
        first_joined = (
            select(ParticipationORM.collective_id)
            .where(ParticipationORM.event_id == EventORM.id)
            .order_by(ParticipationORM.created_at, ParticipationORM.id)
            .limit(1)
            .scalar_subquery()
        )
        organizer_is_collective = (
            select(CollectiveORM.id)
            .where(CollectiveORM.id == EventORM.organizer_id)
            .exists()
        )
        owner = case(
            (organizer_is_collective, EventORM.organizer_id), else_=first_joined
        )
        stmt = (
            select(
                EventORM.id, EventStatusORM.name, EventORM.date, EventORM.location_id
            )
            .join(EventStatusORM, EventStatusORM.id == EventORM.status_id)
            .where(EventStatusORM.name.in_(list(statuses)), owner == collective_id)
        )
        return [
            (row[0], row[1], row[2], row[3]) for row in (await self.execute(stmt)).all()
        ]

    async def lock_status(self, event_id: UUID) -> str | None:
        stmt = (
            select(EventStatusORM.name)
            .select_from(EventORM)
            .join(EventStatusORM, EventStatusORM.id == EventORM.status_id)
            .where(EventORM.id == event_id)
            .with_for_update(of=EventORM)
        )
        return (await self.execute(stmt)).scalar_one_or_none()
