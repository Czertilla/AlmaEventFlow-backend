import datetime
from dataclasses import replace
from uuid import UUID

from core.schema.error import ErrorCode
from core.service.base import BaseService, required_transaction
from core.utils.exc.http import VancedHTTPException
from event.dto.collective_profile import CollectiveInfoDTO, CollectiveMemberItemDTO
from event.dto.collective_settings import RosterPeriodDTO
from event.dto.feed import EventFilterViewDTO, FeedDirection
from event.dto.member_profile import (
    MemberPersonDTO,
    MemberProfilePeriodDTO,
    ProfileViewerDTO,
)
from event.dto.roster import (
    CollectiveProfileSummaryDTO,
    CollectiveRosterPageDTO,
    MatrixPageDTO,
    MatrixPageParamsDTO,
    MemberPageQueryDTO,
    PlaceRowDTO,
    PlacesPageDTO,
    ProfileMemberOrder,
    ProfileMembersPageDTO,
    ProfileMembersQueryDTO,
    RosterOrder,
)
from event.exc.event import (
    CollectiveNotExistsException,
    ParticipationNotExistsException,
)
from event.service.attendance_stats import (
    by_day,
    by_event,
    by_month,
    by_type,
    shown_attendance,
    summarize_collective,
    to_item,
)
from event.service.collective_profile import CollectiveProfileService, period_bounds
from event.service.collective_view import MAX_RANGE_EVENTS, CollectiveViewService
from event.service.member_profile import COUNTED_STATUSES
from event.service.roster import (
    collective_spec,
    one_row_per_member,
    personal_spec,
    read_roster,
    roster_query,
    spec_for,
)
from event.service.window import read_window
from event.uow.collective_read import CollectiveReadUOW


class CollectiveReadService(BaseService[CollectiveReadUOW]):
    """The member lists of a collective's pages, sorted, filtered and paged on the
    server."""

    @required_transaction
    async def _access(self, collective_id: UUID, viewer: ProfileViewerDTO) -> bool:
        """Whether the viewer manages the collective; a stranger is refused."""
        collective = await self.uow.collectives.get_by_id(collective_id)
        if collective is None:
            raise CollectiveNotExistsException()
        if viewer.is_superuser or (
            viewer.person_id is not None and collective.principal_id == viewer.person_id
        ):
            return True
        if viewer.person_id is not None and viewer.person_id in (
            await self.uow.members.active_person_ids_of(collective_id)
        ):
            return False
        raise VancedHTTPException(
            status_code=403, detail=ErrorCode.NOT_COLLECTIVE_MEMBER
        )

    @required_transaction
    async def _manage(self, collective_id: UUID, viewer: ProfileViewerDTO) -> None:
        collective = await self.uow.collectives.get_by_id(collective_id)
        if collective is None:
            raise CollectiveNotExistsException()
        if not viewer.is_superuser and viewer.person_id != collective.principal_id:
            raise VancedHTTPException(
                status_code=403, detail=ErrorCode.NOT_COLLECTIVE_PRINCIPAL
            )

    async def roster(
        self,
        collective_id: UUID,
        viewer: ProfileViewerDTO,
        members: MemberPageQueryDTO,
    ) -> CollectiveRosterPageDTO:
        async with self.uow:
            await self._access(collective_id, viewer)
            spec = await spec_for(self.uow.collective_settings, collective_id, members)
            page = await read_roster(
                self.uow.roster,
                self.uow.view,
                collective_id,
                spec,
                roster_query(members),
            )
            return CollectiveRosterPageDTO(
                collective_id=collective_id,
                roles=page.roles,
                rows=page.rows,
                next_cursor=page.next_cursor,
            )

    async def matrix(
        self,
        collective_id: UUID,
        viewer: ProfileViewerDTO,
        params: MatrixPageParamsDTO,
    ) -> MatrixPageDTO:
        """A page of members against a window of events, with the places where they
        cross. Given both ends of a range the window is the range."""
        ranged = params.date_from is not None and params.date_to is not None
        filters = EventFilterViewDTO(
            collective_ids=[collective_id],
            date_from=params.date_from,
            date_to=params.date_to,
        )
        async with self.uow:
            await self._manage(collective_id, viewer)
            spec = await spec_for(
                self.uow.collective_settings, collective_id, params.members
            )
            page = await read_roster(
                self.uow.roster,
                self.uow.view,
                collective_id,
                spec,
                roster_query(params.members),
            )
            window = await read_window(
                self.uow.view,
                None,
                filters,
                direction=FeedDirection.future if ranged else params.direction,
                anchor=(params.date_from if ranged else params.anchor)
                or datetime.date.today(),
                cursor=None if ranged else params.cursor,
                limit=MAX_RANGE_EVENTS if ranged else params.limit,
            )
            views = CollectiveViewService(self.uow)
            events, participation_ids = await views._events(  # pyright: ignore[reportPrivateUsage]  # composed in this transaction
                collective_id, window.rows
            )
            attendances = await self.uow.view.attendances_of_members(
                participation_ids, {row.member.id for row in page.rows}
            )
            return MatrixPageDTO(
                roles=page.roles,
                rows=page.rows,
                next_member_cursor=page.next_cursor,
                events=events,
                attendances=[shown_attendance(a) for a in attendances],
                has_more_past=False if ranged else window.has_more_past,
                has_more_future=window.has_more_future,
                past_cursor=None if ranged else window.past_cursor,
                future_cursor=None if ranged else window.future_cursor,
            )

    async def profile(
        self,
        collective_id: UUID,
        period: MemberProfilePeriodDTO,
        viewer: ProfileViewerDTO,
        *,
        today: datetime.date | None = None,
    ) -> CollectiveProfileSummaryDTO:
        """The collective's card and its counts; the members come page by page."""
        today = today or datetime.date.today()
        date_from, date_to = period_bounds(period, today)
        async with self.uow:
            can_manage = await self._access(collective_id, viewer)
            profiles = CollectiveProfileService(self.uow)
            collective = await profiles._read_collective(collective_id)  # pyright: ignore[reportPrivateUsage]  # composed in this transaction
            principal = await profiles._principal(collective)  # pyright: ignore[reportPrivateUsage]  # composed in this transaction
            rows = await profiles._history(collective_id, date_from, date_to)  # pyright: ignore[reportPrivateUsage]  # composed in this transaction
            years = await profiles._years(collective_id)  # pyright: ignore[reportPrivateUsage]  # composed in this transaction
            active, listed = await self.uow.roster.counted(
                collective_id,
                RosterPeriodDTO(date_from, date_to, today, COUNTED_STATUSES),
            )
            info = CollectiveInfoDTO(
                id=collective.id,
                name=collective.name,
                is_verified=collective.is_verified,
                principal=principal,
                active_members=active,
            )
        items = [to_item(row, today) for row in rows]
        return CollectiveProfileSummaryDTO(
            collective=info,
            can_manage=can_manage,
            date_from=date_from,
            date_to=date_to,
            years=years,
            summary=summarize_collective(items),
            by_type=by_type(items),
            by_month=by_month(items),
            days=by_day(items),
            events=by_event(items),
            member_total=listed if can_manage else active,
        )

    async def profile_members(
        self,
        collective_id: UUID,
        query: ProfileMembersQueryDTO,
        viewer: ProfileViewerDTO,
        *,
        today: datetime.date | None = None,
    ) -> ProfileMembersPageDTO:
        """The active members and, for the leader and superusers, the former ones with
        places in the period, with their counts, in the order asked for."""
        today = today or datetime.date.today()
        date_from, date_to = period_bounds(
            MemberProfilePeriodDTO(query.date_from, query.date_to), today
        )
        async with self.uow:
            can_manage = await self._access(collective_id, viewer)
            if query.order is ProfileMemberOrder.COLLECTIVE:
                spec = one_row_per_member(
                    await collective_spec(self.uow.collective_settings, collective_id)
                )
            else:
                spec = personal_spec(RosterOrder.NAME, [])
            members = MemberPageQueryDTO(
                limit=query.limit, cursor=query.cursor, search=query.search
            )
            period = RosterPeriodDTO(
                date_from,
                date_to,
                today,
                COUNTED_STATUSES,
                by_rate=query.order is ProfileMemberOrder.RATE,
            )
            page = await read_roster(
                self.uow.roster,
                self.uow.view,
                collective_id,
                spec,
                replace(
                    roster_query(members), period=period, include_inactive=can_manage
                ),
            )
            rows = [
                CollectiveMemberItemDTO(
                    member_id=r.id,
                    person=MemberPersonDTO(
                        id=r.person_id,
                        surname=r.surname,
                        name=r.name,
                        patronymic=r.patronymic,
                    ),
                    is_active=r.is_active,
                    past=r.past,
                    rate=r.attended / r.past if r.past else None,
                    attended=r.attended,
                    absent=r.absent,
                    unmarked=r.unmarked,
                    upcoming=r.upcoming,
                )
                for r in page.found
            ]
            return ProfileMembersPageDTO(
                date_from=date_from,
                date_to=date_to,
                rows=rows,
                next_cursor=page.next_cursor,
            )

    async def places(
        self,
        participation_id: UUID,
        viewer: ProfileViewerDTO,
        members: MemberPageQueryDTO,
    ) -> PlacesPageDTO:
        """The places of a participation in the collective's order (or the reader's
        own), for the leader, the members and superusers of its collective."""
        async with self.uow:
            view = self.uow.view
            participation = await view.participation(participation_id)
            if participation is None or not await view.by_ids(
                viewer, [participation.event_id], templates=True
            ):
                raise ParticipationNotExistsException()
            collective_id = participation.collective_id
            if not await self._can_view(collective_id, viewer):
                raise VancedHTTPException(
                    status_code=403, detail=ErrorCode.NOT_COLLECTIVE_MEMBER
                )
            spec = await spec_for(self.uow.collective_settings, collective_id, members)
            page = await read_roster(
                self.uow.roster,
                view,
                collective_id,
                spec,
                replace(roster_query(members), declared_to=participation_id),
            )
            places = {
                a.member_id: shown_attendance(a)
                for a in await view.attendances_of_members(
                    [participation_id], {row.member.id for row in page.rows}
                )
            }
            return PlacesPageDTO(
                participation_id=participation_id,
                collective_id=collective_id,
                rows=[
                    PlaceRowDTO(
                        member=row.member,
                        role_id=row.role_id,
                        attendance=places[row.member.id],
                    )
                    for row in page.rows
                    if row.member.id in places
                ],
                next_cursor=page.next_cursor,
            )

    @required_transaction
    async def _can_view(self, collective_id: UUID, viewer: ProfileViewerDTO) -> bool:
        if viewer.is_superuser:
            return True
        if viewer.person_id is None:
            return False
        collective = await self.uow.collectives.get_by_id(collective_id)
        if collective is not None and collective.principal_id == viewer.person_id:
            return True
        memberships = await self.uow.members.get_by_person_id(viewer.person_id)
        return any(m.collective_id == collective_id for m in memberships)
