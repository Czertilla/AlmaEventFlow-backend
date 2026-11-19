import asyncio
import json
import time
from collections.abc import AsyncIterator
from uuid import UUID

from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse

from core.config.settings import settings
from core.dependencies.auth import UserJWTDep
from core.utils.live import StreamOwner, hub
from event.api.v3.docs import STREAM_ERRORS, TICKET_ERRORS
from event.api.v3.schema.stream import StreamTicket
from event.exc.onboarding import PersonRequiredException, TicketInvalidException

router = APIRouter(prefix="/me", tags=["me"])

RETRY_MS = 5000
HEADERS = {
    "Cache-Control": "no-cache, no-transform",
    "X-Accel-Buffering": "no",
    "Connection": "keep-alive",
}


@router.post("/stream/ticket", responses={**TICKET_ERRORS})
async def issue_stream_ticket(user: UserJWTDep) -> StreamTicket:
    """A ticket for one stream: `EventSource` sends no headers, so the stream is
    opened with this instead of the token. It works once and soon expires."""
    if user.person_id is None:
        raise PersonRequiredException()
    ticket = await hub.issue_ticket(StreamOwner(user.id, user.person_id))
    return StreamTicket(ticket=ticket, expires_in=settings.LIVE_TICKET_TTL_SECONDS)


@router.get(
    "/stream",
    response_class=StreamingResponse,
    responses={
        200: {
            "content": {"text/event-stream": {}},
            "description": "Server-sent events",
        },
        **STREAM_ERRORS,
    },
)
async def open_stream(ticket: str = Query(max_length=128)) -> StreamingResponse:
    """What changed for the caller, as server-sent events: `changed` with
    `{topic, id, deleted}` (`todo`: read the list again; `onboarding`: read that
    one again, or drop it when `deleted`), `ready` once at the start and a comment
    line as a heartbeat. The data is never in the event. The stream ends after a
    while; the client opens a new one with a new ticket and reads everything
    again, as it does after any break."""
    owner = await hub.redeem_ticket(ticket)
    if owner is None:
        raise TicketInvalidException()
    return StreamingResponse(
        _events(owner.person_id), media_type="text/event-stream", headers=HEADERS
    )


async def _events(person_id: UUID) -> AsyncIterator[str]:
    deadline = time.monotonic() + settings.LIVE_STREAM_MAX_SECONDS
    async with hub.subscribe(person_id) as queue:
        yield f"retry: {RETRY_MS}\n\n"
        yield "event: ready\ndata: {}\n\n"
        while (left := deadline - time.monotonic()) > 0:
            try:
                event = await asyncio.wait_for(
                    queue.get(), min(settings.LIVE_HEARTBEAT_SECONDS, left)
                )
            except TimeoutError:
                yield ": ping\n\n"
                continue
            if event is None:
                break
            yield f"event: changed\ndata: {json.dumps(event.payload())}\n\n"
