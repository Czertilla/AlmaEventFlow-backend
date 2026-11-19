import asyncio
import json
import secrets
import time
from collections.abc import AsyncGenerator, Collection
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass
from enum import StrEnum
from logging import getLogger
from typing import Any, Protocol
from uuid import UUID

from core.config.settings import settings
from core.utils.tasks import track

logger = getLogger(__name__)

CHANNEL = "live:changed"
TICKET_PREFIX = "live:ticket:"
QUEUE_SIZE = 64


class LiveTopic(StrEnum):
    TODO = "todo"
    ONBOARDING = "onboarding"


@dataclass(frozen=True, slots=True)
class LiveEvent:
    """What changed, never the data: the client reads it again."""

    topic: LiveTopic
    id: str | None = None
    deleted: bool = False

    def payload(self) -> dict[str, Any]:
        return {"topic": self.topic.value, "id": self.id, "deleted": self.deleted}


@dataclass(frozen=True, slots=True)
class StreamOwner:
    user_id: UUID
    person_id: UUID


class _Store(Protocol):
    async def put_ticket(self, ticket: str, owner: StreamOwner, ttl: int) -> None: ...
    async def take_ticket(self, ticket: str) -> StreamOwner | None: ...
    async def publish(self, person_ids: list[UUID], event: LiveEvent) -> None: ...
    async def listen(self, hub: "LiveHub") -> None: ...


class _MemoryStore:
    def __init__(self) -> None:
        self._tickets: dict[str, tuple[StreamOwner, float]] = {}

    async def put_ticket(self, ticket: str, owner: StreamOwner, ttl: int) -> None:
        now = time.monotonic()
        self._tickets = {
            key: value for key, value in self._tickets.items() if value[1] > now
        }
        self._tickets[ticket] = (owner, now + ttl)

    async def take_ticket(self, ticket: str) -> StreamOwner | None:
        found = self._tickets.pop(ticket, None)
        if found is None or found[1] <= time.monotonic():
            return None
        return found[0]

    async def publish(self, person_ids: list[UUID], event: LiveEvent) -> None:
        return None

    async def listen(self, hub: "LiveHub") -> None:
        return None


class _RedisStore:
    def __init__(self, url: str) -> None:
        from redis.asyncio import Redis

        self._redis: Any = Redis.from_url(url)  # pyright: ignore[reportUnknownMemberType]  # redis-py leaves from_url **kwargs untyped

    async def put_ticket(self, ticket: str, owner: StreamOwner, ttl: int) -> None:
        value = json.dumps({k: str(v) for k, v in asdict(owner).items()})
        await self._redis.set(TICKET_PREFIX + ticket, value, ex=ttl)

    async def take_ticket(self, ticket: str) -> StreamOwner | None:
        raw = await self._redis.getdel(TICKET_PREFIX + ticket)
        if raw is None:
            return None
        data = json.loads(raw)
        return StreamOwner(UUID(data["user_id"]), UUID(data["person_id"]))

    async def publish(self, person_ids: list[UUID], event: LiveEvent) -> None:
        message = {"person_ids": [str(p) for p in person_ids], **event.payload()}
        await self._redis.publish(CHANNEL, json.dumps(message))

    async def listen(self, hub: "LiveHub") -> None:
        pubsub = self._redis.pubsub()
        await pubsub.subscribe(CHANNEL)
        try:
            async for message in pubsub.listen():
                if message.get("type") != "message":
                    continue
                data = json.loads(message["data"])
                hub.deliver(
                    [UUID(p) for p in data["person_ids"]],
                    LiveEvent(LiveTopic(data["topic"]), data["id"], data["deleted"]),
                )
        finally:
            await pubsub.aclose()


class LiveHub:
    """Fan-out of "what changed" to the open streams of a person.

    With the `memory` store a change reaches only the streams of this process,
    which is the whole picture in the monolith and in a service with one worker.
    With `redis` every process publishes to one channel and every process hands
    what it hears to its own streams.
    """

    def __init__(self, store: _Store | None = None) -> None:
        self._store: _Store = store or _MemoryStore()
        self._remote = not isinstance(self._store, _MemoryStore)
        self._streams: dict[UUID, list[asyncio.Queue[LiveEvent | None]]] = {}
        self._listener: asyncio.Task[None] | None = None

    async def issue_ticket(self, owner: StreamOwner) -> str:
        ticket = secrets.token_urlsafe(32)
        await self._store.put_ticket(ticket, owner, settings.LIVE_TICKET_TTL_SECONDS)
        return ticket

    async def redeem_ticket(self, ticket: str) -> StreamOwner | None:
        return await self._store.take_ticket(ticket)

    async def publish(self, person_ids: Collection[UUID], event: LiveEvent) -> None:
        """Never fails the caller: a lost update costs only the client's next poll."""
        targets = list(dict.fromkeys(person_ids))
        if not targets:
            return
        try:
            if self._remote:
                await self._store.publish(targets, event)
            else:
                self.deliver(targets, event)
        except Exception:
            logger.exception("A live update was not published")

    def deliver(self, person_ids: Collection[UUID], event: LiveEvent) -> None:
        for person_id in person_ids:
            for queue in self._streams.get(person_id, []):
                _put(queue, event)

    @asynccontextmanager
    async def subscribe(
        self, person_id: UUID
    ) -> AsyncGenerator[asyncio.Queue[LiveEvent | None]]:
        queue: asyncio.Queue[LiveEvent | None] = asyncio.Queue(QUEUE_SIZE)
        streams = self._streams.setdefault(person_id, [])
        streams.append(queue)
        while len(streams) > settings.LIVE_STREAMS_PER_PERSON:
            _put(streams.pop(0), None)
        self._ensure_listener()
        try:
            yield queue
        finally:
            if queue in streams:
                streams.remove(queue)
            if not streams and self._streams.get(person_id) is streams:
                del self._streams[person_id]

    def open_streams(self, person_id: UUID) -> int:
        return len(self._streams.get(person_id, []))

    def _ensure_listener(self) -> None:
        if not self._remote:
            return
        if self._listener is None or self._listener.done():
            self._listener = track(asyncio.create_task(self._listen()))

    async def _listen(self) -> None:
        delay = 1.0
        while True:
            try:
                await self._store.listen(self)
                delay = 1.0
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception(
                    "Live updates lost their channel, retrying in %ss", delay
                )
                await asyncio.sleep(delay)
                delay = min(delay * 2, 30.0)

    async def close(self) -> None:
        """Ends every open stream, so a shutdown does not wait for them; the hub
        stays usable for streams opened after it."""
        for streams in self._streams.values():
            for queue in streams:
                _put(queue, None)
        if self._listener is not None:
            self._listener.cancel()
            self._listener = None


def _put(queue: "asyncio.Queue[LiveEvent | None]", item: LiveEvent | None) -> None:
    if queue.full():
        queue.get_nowait()
    queue.put_nowait(item)


def _build() -> LiveHub:
    if settings.LIVE_HUB == "redis":
        return LiveHub(_RedisStore(settings.REDIS_URL))
    if settings.LIVE_HUB != "memory":
        logger.warning(
            "Unknown LIVE_HUB %r, live updates stay in the process", settings.LIVE_HUB
        )
    return LiveHub()


hub = _build()


async def publish(person_ids: Collection[UUID], event: LiveEvent) -> None:
    await hub.publish(person_ids, event)
