from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from logging import getLogger
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from core.broker.rpc import rpc_call
from core.config.settings import settings
from core.enum.notify import NotificationType
from core.enum.rpc import ProfileRPC
from core.schema.error import ErrorCode
from core.schema.message.notify import NotificationRequest
from core.schema.message.profile import (
    CollectiveMemberData,
    CollectivePendingRequest,
    CollectivePendingResponse,
)
from core.service.base import BaseService, required_transaction
from core.utils.exc.http import VancedHTTPException
from core.utils.notify import send_notification
from core.utils.tz import as_aware
from event.dto.collective_settings import (
    PendingSummaryDTO,
    ReminderKind,
    ReminderRuleDTO,
    ReminderTarget,
    SettingsViewerDTO,
    StatusAnchor,
    StatusRuleDTO,
    parse,
)
from event.enum.status import EventStatusEnumV1
from event.exc.event import CollectiveNotExistsException
from event.exc.settings import ReminderCooldownException
from event.service.event import EventService, EventSnapshot
from event.service.status_conditions import CONDITIONS, EventFacts, Fact, needed
from event.uow.settings import AutomationUOW, AutoStatusUOW

logger = getLogger(__name__)

RPC_TIMEOUT_S = 5.0
CLAIM_LIMIT = 20
REMINDER_PERIOD = timedelta(hours=1)


def display_zone() -> tzinfo:
    if settings.DISPLAY_TIMEZONE:
        try:
            return ZoneInfo(settings.DISPLAY_TIMEZONE)
        except (ZoneInfoNotFoundError, ValueError):
            pass
    return UTC


def anchor_of(
    anchor: StatusAnchor,
    span: tuple[datetime, datetime] | None,
    day: date | None,
) -> datetime | None:
    """The moment a rule counts from: a stage boundary, else midnight of the date."""
    if span is not None:
        return as_aware(
            span[0] if anchor == StatusAnchor.FIRST_STAGE_START else span[1]
        )
    if day is not None:
        return datetime.combine(day, time(0), tzinfo=display_zone())
    return None


async def _pending_rpc(
    collective_id: UUID, members: dict[UUID, datetime]
) -> CollectivePendingResponse:
    if not members:
        return CollectivePendingResponse(has_policy=False, items=[])
    return await rpc_call(
        ProfileRPC.COLLECTIVE_PENDING,
        CollectivePendingRequest(
            collective_id=collective_id,
            members=[
                CollectiveMemberData(person_id=person_id, activated_at=at)
                for person_id, at in members.items()
            ],
        ),
        CollectivePendingResponse,
        timeout_s=RPC_TIMEOUT_S,
    )


def _requests(
    collective_id: UUID,
    collective_name: str,
    kind: ReminderKind,
    targets: Sequence[ReminderTarget],
) -> list[NotificationRequest]:
    title = f"Напоминание: «{collective_name}»"
    data = {
        "kind": "collective_reminder",
        "reminder": kind.value,
        "collective_id": str(collective_id),
    }
    if kind != ReminderKind.ATTENDANCE:
        body = (
            "Подтвердите политику доступа к данным коллектива в списке «Что сделать»."
            if kind == ReminderKind.CONSENT
            else "Заполните данные, нужные коллективу, в списке «Что сделать»."
        )
        return [
            NotificationRequest(
                person_ids=sorted({t.person_id for t in targets}),
                type=NotificationType.collective_reminder,
                title=title,
                body=body,
                action_url=settings.FRONTEND_URL,
                data=data,
            )
        ]
    by_event: dict[UUID | None, list[ReminderTarget]] = defaultdict(list)
    for target in targets:
        by_event[target.target_id].append(target)
    return [
        NotificationRequest(
            person_ids=sorted({t.person_id for t in group}),
            type=NotificationType.collective_reminder,
            title=title,
            body=f"Отметьте участие в мероприятии «{group[0].label or ''}».",
            action_url=f"{settings.FRONTEND_URL}/event/{event_id}",
            data={**data, "event_id": str(event_id)},
        )
        for event_id, group in by_event.items()
    ]


class ReminderService(BaseService[AutomationUOW]):
    """Reminders of what members of a collective owe it: marks, a consent, fields.
    By the collective's schedule (`reminders` of its settings) or by the leader's
    bell. Every one sent is a row of `collective_reminder_log`."""

    async def pending(
        self, collective_id: UUID, viewer: SettingsViewerDTO, event_id: UUID | None
    ) -> PendingSummaryDTO:
        async with self.uow:
            await self._lead(collective_id, viewer)
            attendance = await self.uow.automation.unmarked(collective_id, event_id)
            members = await self.uow.members.active_memberships_of(collective_id)
            now = datetime.now(UTC)
            cooldown = {
                kind: await self._cooldown_left(
                    collective_id,
                    kind,
                    event_id if kind == ReminderKind.ATTENDANCE else None,
                    now,
                )
                for kind in ReminderKind
            }
        consent: int | None = None
        fill: int | None = None
        has_policy = False
        try:
            answer = await _pending_rpc(collective_id, members)
            has_policy = answer.has_policy
            consent = sum(1 for item in answer.items if item.needs_consent)
            fill = sum(1 for item in answer.items if item.missing_fields)
        except Exception:
            logger.exception(
                "The profile service did not answer %s", ProfileRPC.COLLECTIVE_PENDING
            )
        return PendingSummaryDTO(
            collective_id=collective_id,
            event_id=event_id,
            attendance=len({person for person, _, _ in attendance}),
            consent=consent,
            fill_fields=fill,
            has_policy=has_policy,
            cooldown_seconds=cooldown,
        )

    async def send_now(
        self,
        collective_id: UUID,
        viewer: SettingsViewerDTO,
        kind: ReminderKind,
        event_id: UUID | None,
    ) -> int:
        target_id = event_id if kind == ReminderKind.ATTENDANCE else None
        async with self.uow:
            await self._lead(collective_id, viewer)
            left = await self._cooldown_left(
                collective_id, kind, target_id, datetime.now(UTC)
            )
        if left > 0:
            raise ReminderCooldownException(headers={"Retry-After": str(left)})
        targets = await self._targets(collective_id, kind, event_id, None)
        return await self._send(
            collective_id,
            kind,
            targets,
            manual=True,
            actor=viewer.person_id,
            target_id=target_id,
        )

    async def run_due(self, now: datetime) -> int:
        async with self.uow as uow:
            claimed = await self._claim(now)
            await uow.commit()
        for collective_id, rules in claimed:
            for kind, rule in rules.items():
                try:
                    targets = await self._targets(collective_id, kind, None, rule)
                    await self._send(collective_id, kind, targets, manual=False)
                except Exception:
                    logger.exception(
                        "Reminders %s of collective %s failed", kind, collective_id
                    )
        return len(claimed)

    @required_transaction
    async def _claim(
        self, now: datetime
    ) -> list[tuple[UUID, dict[ReminderKind, ReminderRuleDTO]]]:
        rows = await self.uow.collective_settings.claim_due(
            "reminders_due_at", now, CLAIM_LIMIT
        )
        claimed: list[tuple[UUID, dict[ReminderKind, ReminderRuleDTO]]] = []
        for row in rows:
            rules = {k: r for k, r in parse(row.data).reminders.items() if r.enabled}
            row.reminders_due_at = now + REMINDER_PERIOD if rules else None
            claimed.append((row.collective_id, rules))
        await self.uow.collective_settings.session.flush()
        return claimed

    async def _targets(
        self,
        collective_id: UUID,
        kind: ReminderKind,
        event_id: UUID | None,
        rule: ReminderRuleDTO | None,
    ) -> list[ReminderTarget]:
        """Who owes `kind` now; with a `rule`, those reminded within its interval
        and the places of events that ended less than `after_hours` ago are left out."""
        now = datetime.now(UTC)
        async with self.uow:
            if kind == ReminderKind.ATTENDANCE:
                rows = await self.uow.automation.unmarked(collective_id, event_id)
                spans = await self.uow.view.stage_spans({e for _, e, _ in rows})
                targets = [
                    ReminderTarget(person_id, event, name)
                    for person_id, event, name in rows
                    if rule is None
                    or event not in spans
                    or as_aware(spans[event][1]) + timedelta(hours=rule.after_hours)
                    <= now
                ]
                members: dict[UUID, datetime] = {}
            else:
                targets = []
                members = await self.uow.members.active_memberships_of(collective_id)
            last: dict[tuple[UUID, UUID | None], datetime] = {}
            if rule is not None:
                last = await self.uow.reminder_log.last_sent(
                    collective_id,
                    kind.value,
                    {t.person_id for t in targets} | set(members),
                )
        if kind != ReminderKind.ATTENDANCE:
            answer = await _pending_rpc(collective_id, members)
            targets = [
                ReminderTarget(item.person_id, None)
                for item in answer.items
                if (
                    item.needs_consent
                    if kind == ReminderKind.CONSENT
                    else item.missing_fields
                )
            ]
        if rule is None:
            return targets
        since = now - timedelta(hours=rule.interval_hours)
        return [
            t
            for t in targets
            if (sent := last.get((t.person_id, t.target_id))) is None or sent < since
        ]

    async def _send(
        self,
        collective_id: UUID,
        kind: ReminderKind,
        targets: Sequence[ReminderTarget],
        *,
        manual: bool,
        actor: UUID | None = None,
        target_id: UUID | None = None,
    ) -> int:
        """Journals the reminders, then hands them to notify after the commit. A
        manual bell with nobody to remind still journals one row, for its cooldown."""
        rows = [
            {
                "collective_id": collective_id,
                "kind": kind.value,
                "target_id": t.target_id,
                "person_id": t.person_id,
                "manual": manual,
                "actor_person_id": actor,
            }
            for t in targets
        ]
        if not rows and not manual:
            return 0
        async with self.uow as uow:
            name = await self.uow.members.collective_name(collective_id) or ""
            if not rows and actor is not None:
                rows = [
                    {
                        "collective_id": collective_id,
                        "kind": kind.value,
                        "target_id": target_id,
                        "person_id": actor,
                        "manual": True,
                        "actor_person_id": actor,
                    }
                ]
            await self._journal(rows)
            await uow.commit()
        for request in _requests(collective_id, name, kind, targets) if targets else []:
            try:
                await send_notification(request)
            except Exception:
                logger.exception(
                    "A reminder of collective %s was not sent", collective_id
                )
        return len({t.person_id for t in targets})

    @required_transaction
    async def _journal(self, rows: Sequence[Mapping[str, object]]) -> None:
        await self.uow.reminder_log.record(rows)

    @required_transaction
    async def _cooldown_left(
        self,
        collective_id: UUID,
        kind: ReminderKind,
        target_id: UUID | None,
        now: datetime,
    ) -> int:
        last = await self.uow.reminder_log.last_manual(
            collective_id, kind.value, target_id
        )
        if last is None:
            return 0
        ready = as_aware(last) + timedelta(
            minutes=settings.REMINDER_MANUAL_COOLDOWN_MINUTES
        )
        return max(0, int((ready - now).total_seconds()) + 1) if ready > now else 0

    @required_transaction
    async def _lead(self, collective_id: UUID, viewer: SettingsViewerDTO) -> None:
        collective = await self.uow.collectives.get_by_id(collective_id)
        if collective is None:
            raise CollectiveNotExistsException()
        if not viewer.is_superuser and (
            viewer.person_id is None or collective.principal_id != viewer.person_id
        ):
            raise VancedHTTPException(
                status_code=403, detail=ErrorCode.NOT_COLLECTIVE_PRINCIPAL
            )


class StatusAutomationService(BaseService[AutoStatusUOW]):
    """Moves events of a collective between statuses by its `status_rules`: the
    first rule whose status, moment and condition hold, once per event and rule.
    The rules of an event are its organizer's, else its first collective's."""

    async def run_due(self, now: datetime) -> int:
        async with self.uow as uow:
            claimed = await self._claim(now)
            await uow.commit()
        moved = 0
        for collective_id, rules in claimed:
            try:
                for event_id, rule in await self._decide(collective_id, rules, now):
                    moved += await self._transition(event_id, collective_id, rule)
            except Exception:
                logger.exception("Status rules of collective %s failed", collective_id)
        return moved

    @required_transaction
    async def _claim(self, now: datetime) -> list[tuple[UUID, list[StatusRuleDTO]]]:
        rows = await self.uow.collective_settings.claim_due(
            "statuses_due_at", now, CLAIM_LIMIT
        )
        claimed: list[tuple[UUID, list[StatusRuleDTO]]] = []
        for row in rows:
            rules = parse(row.data).status_rules
            row.statuses_due_at = (
                now + timedelta(seconds=settings.AUTOMATION_POLL_SECONDS)
                if rules
                else None
            )
            if rules:
                claimed.append((row.collective_id, rules))
        await self.uow.collective_settings.session.flush()
        return claimed

    async def _decide(
        self, collective_id: UUID, rules: Sequence[StatusRuleDTO], now: datetime
    ) -> list[tuple[UUID, StatusRuleDTO]]:
        async with self.uow:
            events = await self.uow.automation.owned_events(
                collective_id, {rule.from_status for rule in rules}
            )
            ids = [event[0] for event in events]
            spans = await self.uow.view.stage_spans(ids)
            facts_needed = needed({rule.condition for rule in rules})
            unmarked = (
                await self.uow.automation.unmarked_counts(ids)
                if Fact.UNMARKED in facts_needed
                else {}
            )
        decided: list[tuple[UUID, StatusRuleDTO]] = []
        for event_id, status, day, location_id in events:
            for rule in rules:
                if rule.from_status != status:
                    continue
                anchor = anchor_of(rule.anchor, spans.get(event_id), day)
                if (
                    anchor is None
                    or anchor + timedelta(minutes=rule.offset_minutes) > now
                ):
                    continue
                facts = EventFacts(
                    location_id=location_id,
                    has_stages=event_id in spans,
                    unmarked=unmarked.get(event_id, 0),
                )
                if CONDITIONS[rule.condition].check(facts):
                    decided.append((event_id, rule))
                    break
        return decided

    async def _transition(
        self, event_id: UUID, collective_id: UUID, rule: StatusRuleDTO
    ) -> int:
        events = EventService(self.uow)
        async with self.uow as uow:
            status = await self.uow.automation.lock_status(event_id)
            if status != rule.from_status or await self.uow.transitions.already(
                event_id, rule.from_status, rule.to_status
            ):
                return 0
            old = EventSnapshot.of(await events._read(event_id))  # pyright: ignore[reportPrivateUsage]  # composed in this transaction
            if old is None or (rule.to_status == "active" and old.date is None):
                return 0
            target = EventStatusEnumV1(rule.to_status)
            status_id = await events._resolve_status_id(target)  # pyright: ignore[reportPrivateUsage]  # composed in this transaction
            event = await events._update(event_id, {"status_id": status_id})  # pyright: ignore[reportPrivateUsage]  # composed in this transaction
            await self.uow.transitions.record(
                event_id,
                collective_id,
                rule.from_status,
                rule.to_status,
                {
                    "anchor": rule.anchor.value,
                    "offset_minutes": rule.offset_minutes,
                    "condition": rule.condition.value,
                },
            )
            await uow.commit()
            logger.info(
                "Event %s moved from %s to %s by a rule of collective %s",
                event_id,
                rule.from_status,
                rule.to_status,
                collective_id,
            )
            await events._publish_activation(old, event)  # pyright: ignore[reportPrivateUsage]  # the same path as a manual change
        return 1
