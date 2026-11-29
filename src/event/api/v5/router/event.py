from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from core.dependencies.auth import UserJWTDep
from event.api.v5.docs import EVENT_READ, PLACES_READ
from event.api.v5.router.collective import viewer_of
from event.api.v5.schema.event_page import EventPageSummary, PlacesPage, PlacesParams
from event.dependency.collective_read import CollectiveReadUOWDep
from event.dependency.view import ViewUOWDep
from event.service.collective_read import CollectiveReadService
from event.service.event_page import EventPageService

router = APIRouter(tags=["event"])


@router.get("/events/{event_id:uuid}", responses={**EVENT_READ})
async def get_event_page_summary(
    event_id: UUID, user: UserJWTDep, uow: ViewUOWDep
) -> EventPageSummary:
    """The event with its stages, its place and every participation with its
    counters and the caller's own place. An event the caller may not see is not
    found."""
    return EventPageSummary.from_dto(
        await EventPageService(uow).summary(event_id, viewer_of(user))
    )


@router.get(
    "/participations/{participation_id:uuid}/attendances",
    responses={**PLACES_READ},
)
async def get_participation_places(
    participation_id: UUID,
    user: UserJWTDep,
    uow: CollectiveReadUOWDep,
    params: Annotated[PlacesParams, Query()],
) -> PlacesPage:
    """A page of the places of a participation with the names and roles of the
    members, in the collective's order or the reader's own. For the leader, the
    members of the collective and superusers."""
    return PlacesPage.from_dto(
        await CollectiveReadService(uow).places(
            participation_id, viewer_of(user), params.to_dto()
        )
    )
