from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from logging import getLogger
from uuid import UUID

from sqlalchemy.exc import IntegrityError

from core.broker.rpc import rpc_call
from core.config.settings import settings
from core.dto.pagination import PageDTO, PageParamDTO, PaginationDTO
from core.enum.notify import NotificationCategory
from core.enum.rpc import ProfileRPC
from core.schema.message.notify import NotificationRequest
from core.schema.message.profile import (
    OnboardingConsentRequest,
    OnboardingConsentResponse,
    PersonAccountsRequest,
    PersonAccountsResponse,
)
from core.service.base import BaseService, required_transaction
from core.utils.live import LiveEvent, LiveTopic, publish
from core.utils.notify import send_notification
from event.dto.member_profile import ProfileViewerDTO
from event.dto.onboarding import (
    CollectiveCardDTO,
    CollectiveDirectoryFilterDTO,
    CollectiveIntakeDTO,
    OnboardingActionsDTO,
    OnboardingDetailDTO,
    OnboardingDTO,
    OnboardingEntryDTO,
    OnboardingFilterDTO,
    OnboardingPersonDTO,
    OnboardingReportDTO,
    PersonIntakeDTO,
    PolicyConsentDTO,
)
from event.enum.onboarding import (
    CLOSING,
    CollectiveRelation,
    OnboardingEntryKind,
    OnboardingSide,
    OnboardingStatus,
)
from event.exc.event import CollectiveNotExistsException, PersonNotExistsException
from event.exc.onboarding import (
    NotPrincipalException,
    NotVerifiedException,
    OnboardingAlreadyMemberException,
    OnboardingAlreadyOpenException,
    OnboardingAlreadyReportedException,
    OnboardingClosedException,
    OnboardingCooldownException,
    OnboardingNotFoundException,
    OnboardingNotYourTurnException,
    OnboardingTooManyException,
    OnboardingUnavailableException,
    PersonRequiredException,
    ProfileUnavailableException,
)
from event.models.collective import CollectiveORM
from event.models.onboarding import OnboardingEntryORM, OnboardingORM
from event.uow.onboarding import OnboardingUOW

logger = getLogger(__name__)

RPC_TIMEOUT_S = 2.0
TEXT_MAX = 1000


async def persons_with_account(person_ids: Sequence[UUID]) -> set[UUID]:
    """Those of the persons that have an account, as profile says."""
    response = await rpc_call(
        ProfileRPC.PERSON_ACCOUNTS,
        PersonAccountsRequest(person_ids=list(person_ids)),
        PersonAccountsResponse,
        timeout_s=RPC_TIMEOUT_S,
    )
    return set(response.person_ids)


def _clean(text: str | None) -> str | None:
    if text is None:
        return None
    stripped = text.strip()
    return stripped[:TEXT_MAX] or None


@dataclass
class _Changes:
    """What to tell after the commit: the onboardings that changed, who sees
    them, and the notifications."""

    onboardings: dict[UUID, set[UUID]] = field(default_factory=dict[UUID, set[UUID]])
    notices: list[NotificationRequest] = field(
        default_factory=list[NotificationRequest]
    )
    consents: list[OnboardingConsentRequest] = field(
        default_factory=list[OnboardingConsentRequest]
    )

    def changed(self, onboarding_id: UUID, people: Collection[UUID | None]) -> None:
        self.onboardings.setdefault(onboarding_id, set()).update(
            p for p in people if p is not None
        )

    async def tell(self) -> None:
        for consent in self.consents:
            try:
                await rpc_call(
                    ProfileRPC.ONBOARDING_CONSENT,
                    consent,
                    OnboardingConsentResponse,
                    timeout_s=RPC_TIMEOUT_S,
                )
            except Exception:
                logger.exception("The consent of a new member was not recorded")
        for onboarding_id, people in self.onboardings.items():
            await publish(people, LiveEvent(LiveTopic.ONBOARDING, str(onboarding_id)))
        everyone = {p for people in self.onboardings.values() for p in people}
        await publish(everyone, LiveEvent(LiveTopic.TODO))
        for notice in self.notices:
            try:
                await send_notification(notice)
            except Exception:
                logger.exception("An onboarding notice was not sent")


class OnboardingService(BaseService[OnboardingUOW]):
    """Joining a collective by agreement of both sides (ADR 0008).

    The candidate asks or the leader invites; the other side accepts or
    declines, the side that opened may withdraw, both may write. Every step is a
    line of the append-only feed; the acceptance makes the member once.
    """

    def __init__(self, uow: OnboardingUOW) -> None:
        super().__init__(uow)
        self._changes = _Changes()

    @required_transaction
    async def _expire(self) -> None:
        for row in await self.uow.onboardings.expire_due():
            collective = await self.uow.onboardings.collective(row.collective_id)
            self._changes.changed(
                row.id,
                [row.person_id, collective.principal_id if collective else None],
            )

    @required_transaction
    async def _collective(self, collective_id: UUID) -> CollectiveORM:
        collective = await self.uow.onboardings.collective(collective_id)
        if collective is None:
            raise CollectiveNotExistsException()
        return collective

    @required_transaction
    async def _side(
        self, onboarding: OnboardingORM, viewer: ProfileViewerDTO
    ) -> OnboardingSide | None:
        if viewer.person_id is None:
            return None
        if onboarding.person_id == viewer.person_id:
            return OnboardingSide.CANDIDATE
        collective = await self.uow.onboardings.collective(onboarding.collective_id)
        if collective is not None and collective.principal_id == viewer.person_id:
            return OnboardingSide.LEADER
        return None

    @required_transaction
    async def _visible(
        self, onboarding_id: UUID, viewer: ProfileViewerDTO, *, lock: bool = False
    ) -> tuple[OnboardingORM, OnboardingSide | None]:
        onboarding = (
            await self.uow.onboardings.for_update(onboarding_id)
            if lock
            else await self.uow.onboardings.get(onboarding_id)
        )
        if onboarding is None:
            raise OnboardingNotFoundException()
        side = await self._side(onboarding, viewer)
        if side is None and not viewer.is_superuser:
            raise OnboardingNotFoundException()
        return onboarding, side

    @required_transaction
    async def _ensure_joinable(
        self, collective: CollectiveORM, person_id: UUID
    ) -> None:
        if collective.principal_id == person_id:
            raise OnboardingAlreadyMemberException()
        if await self.uow.onboardings.membership(collective.id, person_id) is not None:
            raise OnboardingAlreadyMemberException()

    @required_transaction
    async def _ensure_not_open(self, collective_id: UUID, person_id: UUID) -> None:
        if await self.uow.onboardings.open_for(collective_id, person_id) is not None:
            raise OnboardingAlreadyOpenException()

    @required_transaction
    async def _ensure_no_cooldown(
        self, collective_id: UUID, person_id: UUID, side: OnboardingSide
    ) -> None:
        until = await self.uow.onboardings.cooldown_until(
            collective_id, person_id, side, settings.ONBOARDING_COOLDOWN_DAYS
        )
        if until is not None:
            raise OnboardingCooldownException()

    @required_transaction
    async def _open(
        self,
        collective: CollectiveORM,
        person_id: UUID,
        side: OnboardingSide,
        author: UUID,
        comment: str | None,
        consent: PolicyConsentDTO | None = None,
    ) -> OnboardingORM:
        try:
            onboarding = await self.uow.onboardings.open(
                collective.id, person_id, side, author, settings.ONBOARDING_TTL_DAYS
            )
        except IntegrityError as exc:
            raise OnboardingAlreadyOpenException() from exc
        kind = (
            OnboardingEntryKind.REQUEST
            if side == OnboardingSide.CANDIDATE
            else OnboardingEntryKind.INVITE
        )
        await self.uow.onboardings.add_entry(
            onboarding.id,
            collective.id,
            person_id,
            kind,
            side,
            author,
            _clean(comment),
            consent if side == OnboardingSide.CANDIDATE else None,
        )
        self._changes.changed(onboarding.id, [person_id, collective.principal_id])
        return onboarding

    @required_transaction
    async def _detail(
        self, onboarding: OnboardingORM, side: OnboardingSide | None
    ) -> OnboardingDetailDTO:
        entries = await self.uow.onboardings.entries(onboarding.id)
        [dto] = await self._dtos([onboarding], side_of={onboarding.id: side})
        status = OnboardingStatus(onboarding.status)
        open_ = status.is_open
        awaiting = status.awaiting
        actions = OnboardingActionsDTO(
            accept=open_ and side is not None and side == awaiting,
            decline=open_ and side is not None and side == awaiting,
            withdraw=open_ and side is not None and side.value == onboarding.opened_by,
            message=open_ and side is not None,
            report=side is not None,
        )
        return OnboardingDetailDTO(
            onboarding=dto,
            entries=[_entry(entry) for entry in entries],
            actions=actions,
        )

    @required_transaction
    async def _dtos(
        self,
        rows: Sequence[OnboardingORM],
        *,
        side_of: Mapping[UUID, OnboardingSide | None],
    ) -> list[OnboardingDTO]:
        persons = await self.uow.onboardings.persons({row.person_id for row in rows})
        names = await self.uow.onboardings.collective_names(
            {row.collective_id for row in rows}
        )
        last = await self.uow.onboardings.last_entries([row.id for row in rows])
        result: list[OnboardingDTO] = []
        for row in rows:
            person = persons.get(row.person_id)
            status = OnboardingStatus(row.status)
            entry = last.get(row.id)
            result.append(
                OnboardingDTO(
                    id=row.id,
                    collective_id=row.collective_id,
                    collective_name=names.get(row.collective_id, ""),
                    person=OnboardingPersonDTO(
                        id=row.person_id,
                        surname=person.surname if person else "",
                        name=person.name if person else "",
                        patronymic=person.patronymic if person else None,
                    ),
                    status=status,
                    opened_by=OnboardingSide(row.opened_by),
                    awaiting=status.awaiting,
                    my_side=side_of.get(row.id),
                    expires_at=row.expires_at,
                    closed_at=row.closed_at,
                    member_id=row.member_id,
                    created_at=row.created_at,
                    edited_at=row.edited_at,
                    last_entry=_entry(entry) if entry is not None else None,
                )
            )
        return result

    @required_transaction
    async def _close(
        self,
        onboarding: OnboardingORM,
        kind: OnboardingEntryKind,
        side: OnboardingSide,
        author: UUID | None,
        comment: str | None,
        member_id: UUID | None = None,
        consent: PolicyConsentDTO | None = None,
    ) -> OnboardingORM:
        closed = await self.uow.onboardings.close(
            onboarding.id, CLOSING[kind], member_id
        )
        await self.uow.onboardings.add_entry(
            onboarding.id,
            onboarding.collective_id,
            onboarding.person_id,
            kind,
            side,
            author,
            _clean(comment),
            consent if side == OnboardingSide.CANDIDATE else None,
        )
        collective = await self.uow.onboardings.collective(onboarding.collective_id)
        self._changes.changed(
            onboarding.id,
            [onboarding.person_id, collective.principal_id if collective else None],
        )
        return closed

    @required_transaction
    async def _hand_over_consent(self, onboarding: OnboardingORM) -> None:
        agreed = await self.uow.onboardings.consent_entry(onboarding.id)
        member = await self.uow.onboardings.membership(
            onboarding.collective_id, onboarding.person_id
        )
        if agreed is None or agreed.user_id is None or member is None:
            return
        self._changes.consents.append(
            OnboardingConsentRequest(
                collective_id=onboarding.collective_id,
                person_id=onboarding.person_id,
                user_id=agreed.user_id,
                user_agent=agreed.user_agent,
                agreed_at=agreed.created_at,
                activated_at=member.activated_at,
            )
        )

    def _notify(
        self,
        person_ids: Collection[UUID | None],
        title: str,
        body: str,
        onboarding: OnboardingORM,
    ) -> None:
        targets = [p for p in person_ids if p is not None]
        if not targets:
            return
        self._changes.notices.append(
            NotificationRequest(
                person_ids=targets,
                category=NotificationCategory.system,
                title=title,
                body=body,
                action_url=f"{settings.FRONTEND_URL}/onboarding/{onboarding.id}",
                data={
                    "kind": "onboarding",
                    "onboarding_id": str(onboarding.id),
                    "collective_id": str(onboarding.collective_id),
                },
            )
        )

    async def request(
        self,
        viewer: ProfileViewerDTO,
        collective_id: UUID,
        comment: str | None,
        consent: PolicyConsentDTO | None = None,
    ) -> OnboardingDetailDTO:
        """The person asks to join: the collective is confirmed and takes
        requests, the person is not in it and has nothing open with it."""
        candidate = _person(viewer)
        async with self.uow as uow:
            await self._expire()
            collective = await self._collective(collective_id)
            await self._ensure_joinable(collective, candidate)
            if not collective.is_verified or collective.principal_id is None:
                raise OnboardingUnavailableException()
            if await uow.onboardings.collective_closed(collective_id):
                raise OnboardingUnavailableException()
            await self._ensure_not_open(collective_id, candidate)
            await self._ensure_no_cooldown(
                collective_id, candidate, OnboardingSide.CANDIDATE
            )
            if (
                await uow.onboardings.opened_since(
                    side=OnboardingSide.CANDIDATE, person_id=candidate
                )
                >= settings.ONBOARDING_REQUESTS_PER_DAY
            ):
                raise OnboardingTooManyException()
            onboarding = await self._open(
                collective,
                candidate,
                OnboardingSide.CANDIDATE,
                candidate,
                comment,
                consent,
            )
            person = await uow.onboardings.person(candidate)
            who = _name(person.surname, person.name) if person else "Человек"
            self._notify(
                [collective.principal_id],
                "Запрос на вступление",
                f"{who} просит принять в коллектив «{collective.name}».",
                onboarding,
            )
            result = await self._detail(onboarding, OnboardingSide.CANDIDATE)
            await uow.commit()
        await self._changes.tell()
        return result

    async def invite(
        self,
        viewer: ProfileViewerDTO,
        collective_id: UUID,
        person_id: UUID,
        comment: str | None,
    ) -> OnboardingDetailDTO:
        """The leader of a confirmed collective invites a person who has an
        account and takes invitations."""
        leader = _person(viewer)
        async with self.uow as uow:
            await self._expire()
            collective = await self._collective(collective_id)
            if collective.principal_id != leader:
                raise NotPrincipalException()
            if not collective.is_verified:
                raise NotVerifiedException()
            if await uow.onboardings.person(person_id) is None:
                raise PersonNotExistsException()
            await self._ensure_joinable(collective, person_id)
            await self._ensure_not_open(collective_id, person_id)
            await self._ensure_no_cooldown(
                collective_id, person_id, OnboardingSide.LEADER
            )
            if (
                await uow.onboardings.opened_since(
                    side=OnboardingSide.LEADER, collective_id=collective_id
                )
                >= settings.ONBOARDING_INVITES_PER_DAY
            ):
                raise OnboardingTooManyException()
            if await uow.onboardings.blocks_invites(person_id):
                raise OnboardingUnavailableException()
            await uow.commit()
        try:
            with_account = await persons_with_account([person_id])
        except Exception as exc:
            logger.warning(
                "The profile service did not answer %s", ProfileRPC.PERSON_ACCOUNTS
            )
            raise ProfileUnavailableException() from exc
        if person_id not in with_account:
            raise OnboardingUnavailableException()
        async with self.uow as uow:
            collective = await self._collective(collective_id)
            if collective.principal_id != leader:
                raise NotPrincipalException()
            await self._ensure_not_open(collective_id, person_id)
            onboarding = await self._open(
                collective, person_id, OnboardingSide.LEADER, leader, comment
            )
            self._notify(
                [person_id],
                "Приглашение в коллектив",
                f"Вас приглашают в коллектив «{collective.name}».",
                onboarding,
            )
            result = await self._detail(onboarding, OnboardingSide.LEADER)
            await uow.commit()
        await self._changes.tell()
        return result

    async def accept(
        self,
        viewer: ProfileViewerDTO,
        onboarding_id: UUID,
        comment: str | None,
        consent: PolicyConsentDTO | None = None,
    ) -> OnboardingDetailDTO:
        """The awaited side agrees; the person becomes a member. A repeated
        acceptance answers the accepted onboarding and makes nothing."""
        async with self.uow as uow:
            await self._expire()
            onboarding, side = await self._visible(onboarding_id, viewer, lock=True)
            status = OnboardingStatus(onboarding.status)
            if status == OnboardingStatus.ACCEPTED and side is not None:
                return await self._detail(onboarding, side)
            if not status.is_open:
                raise OnboardingClosedException()
            if side is None or side != status.awaiting:
                raise OnboardingNotYourTurnException()
            collective = await self._collective(onboarding.collective_id)
            if not collective.is_verified:
                raise NotVerifiedException()
            existing = await uow.onboardings.membership(
                onboarding.collective_id, onboarding.person_id
            )
            if existing is not None or collective.principal_id == onboarding.person_id:
                closed = await self._close(
                    onboarding,
                    OnboardingEntryKind.CANCEL,
                    OnboardingSide.SYSTEM,
                    None,
                    None,
                )
            else:
                member_id = await uow.onboardings.ensure_member(
                    onboarding.collective_id, onboarding.person_id
                )
                closed = await self._close(
                    onboarding,
                    OnboardingEntryKind.ACCEPT,
                    side,
                    viewer.person_id,
                    comment,
                    member_id,
                    consent,
                )
                await self._hand_over_consent(onboarding)
                if side == OnboardingSide.LEADER:
                    self._notify(
                        [onboarding.person_id],
                        "Вас приняли в коллектив",
                        f"Теперь вы участник коллектива «{collective.name}».",
                        onboarding,
                    )
                else:
                    self._notify(
                        [collective.principal_id],
                        "Приглашение принято",
                        f"В коллективе «{collective.name}» новый участник.",
                        onboarding,
                    )
            result = await self._detail(closed, side)
            await uow.commit()
        await self._changes.tell()
        return result

    async def decline(
        self, viewer: ProfileViewerDTO, onboarding_id: UUID, comment: str | None
    ) -> OnboardingDetailDTO:
        async with self.uow as uow:
            await self._expire()
            onboarding, side = await self._visible(onboarding_id, viewer, lock=True)
            status = OnboardingStatus(onboarding.status)
            if status == OnboardingStatus.DECLINED and side is not None:
                return await self._detail(onboarding, side)
            if not status.is_open:
                raise OnboardingClosedException()
            if side is None or side != status.awaiting:
                raise OnboardingNotYourTurnException()
            collective = await self._collective(onboarding.collective_id)
            closed = await self._close(
                onboarding, OnboardingEntryKind.DECLINE, side, viewer.person_id, comment
            )
            if side == OnboardingSide.LEADER:
                self._notify(
                    [onboarding.person_id],
                    "Запрос отклонён",
                    f"Коллектив «{collective.name}» отклонил ваш запрос.",
                    onboarding,
                )
            else:
                self._notify(
                    [collective.principal_id],
                    "Приглашение отклонено",
                    f"Приглашение в коллектив «{collective.name}» отклонено.",
                    onboarding,
                )
            result = await self._detail(closed, side)
            await uow.commit()
        await self._changes.tell()
        return result

    async def withdraw(
        self, viewer: ProfileViewerDTO, onboarding_id: UUID, comment: str | None
    ) -> OnboardingDetailDTO:
        async with self.uow as uow:
            await self._expire()
            onboarding, side = await self._visible(onboarding_id, viewer, lock=True)
            status = OnboardingStatus(onboarding.status)
            if status == OnboardingStatus.WITHDRAWN and side is not None:
                return await self._detail(onboarding, side)
            if not status.is_open:
                raise OnboardingClosedException()
            if side is None or side.value != onboarding.opened_by:
                raise OnboardingNotYourTurnException()
            closed = await self._close(
                onboarding,
                OnboardingEntryKind.WITHDRAW,
                side,
                viewer.person_id,
                comment,
            )
            result = await self._detail(closed, side)
            await uow.commit()
        await self._changes.tell()
        return result

    async def write(
        self, viewer: ProfileViewerDTO, onboarding_id: UUID, body: str
    ) -> OnboardingDetailDTO:
        text = _clean(body)
        async with self.uow as uow:
            await self._expire()
            onboarding, side = await self._visible(onboarding_id, viewer, lock=True)
            if not OnboardingStatus(onboarding.status).is_open:
                raise OnboardingClosedException()
            if side is None or viewer.person_id is None:
                raise OnboardingNotYourTurnException()
            if (
                await uow.onboardings.written_since(onboarding.id, viewer.person_id, 1)
                >= settings.ONBOARDING_MESSAGES_PER_HOUR
            ):
                raise OnboardingTooManyException()
            await uow.onboardings.add_entry(
                onboarding.id,
                onboarding.collective_id,
                onboarding.person_id,
                OnboardingEntryKind.MESSAGE,
                side,
                viewer.person_id,
                text or "",
            )
            touched = await uow.onboardings.touch(onboarding.id)
            collective = await self._collective(onboarding.collective_id)
            self._changes.changed(
                onboarding.id, [onboarding.person_id, collective.principal_id]
            )
            result = await self._detail(touched, side)
            await uow.commit()
        await self._changes.tell()
        return result

    async def report(
        self, viewer: ProfileViewerDTO, onboarding_id: UUID, reason: str
    ) -> None:
        text = _clean(reason)
        async with self.uow as uow:
            onboarding, side = await self._visible(onboarding_id, viewer)
            if side is None or viewer.person_id is None or text is None:
                raise OnboardingNotYourTurnException()
            if not await uow.onboardings.add_report(
                onboarding, viewer.person_id, side, text
            ):
                raise OnboardingAlreadyReportedException()
            await uow.commit()

    async def read(
        self, viewer: ProfileViewerDTO, onboarding_id: UUID
    ) -> OnboardingDetailDTO:
        async with self.uow as uow:
            await self._expire()
            onboarding, side = await self._visible(onboarding_id, viewer)
            result = await self._detail(onboarding, side)
            await uow.commit()
        await self._changes.tell()
        return result

    async def search(
        self,
        viewer: ProfileViewerDTO,
        filter: OnboardingFilterDTO,
        page: PageParamDTO,
    ) -> PageDTO[OnboardingDTO]:
        async with self.uow as uow:
            await self._expire()
            rows, total = await uow.onboardings.search(
                filter,
                page,
                viewer=viewer.person_id,
                unrestricted=viewer.is_superuser,
            )
            led = (
                set(await uow.onboardings.led_by(viewer.person_id))
                if viewer.person_id is not None
                else set[UUID]()
            )
            side_of = {
                row.id: OnboardingSide.CANDIDATE
                if row.person_id == viewer.person_id
                else OnboardingSide.LEADER
                if row.collective_id in led
                else None
                for row in rows
            }
            items = await self._dtos(rows, side_of=side_of)
            await uow.commit()
        await self._changes.tell()
        return PageDTO(
            items=items,
            pagination=PaginationDTO(page=page.page, limit=page.limit, total=total),
        )

    async def awaiting(self, viewer: ProfileViewerDTO) -> list[OnboardingDTO]:
        """The open onboardings that wait for the viewer's answer."""
        if viewer.person_id is None:
            return []
        async with self.uow as uow:
            rows = await uow.onboardings.awaiting(viewer.person_id)
            side_of = {
                row.id: OnboardingSide.CANDIDATE
                if row.person_id == viewer.person_id
                else OnboardingSide.LEADER
                for row in rows
            }
            return await self._dtos(rows, side_of=side_of)

    async def reports(self, page: PageParamDTO) -> PageDTO[OnboardingReportDTO]:
        async with self.uow as uow:
            rows, total = await uow.onboardings.reports(page)
            items = [
                OnboardingReportDTO(
                    id=report.id,
                    onboarding_id=report.onboarding_id,
                    collective_id=report.collective_id,
                    collective_name=name,
                    person_id=report.person_id,
                    reporter_person_id=report.reporter_person_id,
                    reporter_side=OnboardingSide(report.reporter_side),
                    reason=report.reason,
                    created_at=report.created_at,
                )
                for report, name in rows
            ]
        return PageDTO(
            items=items,
            pagination=PaginationDTO(page=page.page, limit=page.limit, total=total),
        )

    async def collective_intake(
        self, viewer: ProfileViewerDTO, collective_id: UUID, is_open: bool | None = None
    ) -> CollectiveIntakeDTO:
        """Whether the collective takes requests; its leader or a superuser may
        close and open it."""
        async with self.uow as uow:
            collective = await self._collective(collective_id)
            if not viewer.is_superuser and collective.principal_id != viewer.person_id:
                raise NotPrincipalException()
            if is_open is not None:
                await uow.onboardings.set_collective_closed(collective_id, not is_open)
                await uow.commit()
            closed = await uow.onboardings.collective_closed(collective_id)
        return CollectiveIntakeDTO(collective_id=collective_id, is_open=not closed)

    async def my_intake(
        self, viewer: ProfileViewerDTO, accepts_invites: bool | None = None
    ) -> PersonIntakeDTO:
        person_id = _person(viewer)
        async with self.uow as uow:
            if accepts_invites is not None:
                await uow.onboardings.set_blocks_invites(person_id, not accepts_invites)
                await uow.commit()
            blocks = await uow.onboardings.blocks_invites(person_id)
        return PersonIntakeDTO(accepts_invites=not blocks)

    async def directory(
        self,
        viewer: ProfileViewerDTO,
        filter: CollectiveDirectoryFilterDTO,
        page: PageParamDTO,
        ids: Sequence[UUID] | None = None,
    ) -> PageDTO[CollectiveCardDTO]:
        """The collectives with how the viewer stands to each and whether they
        may ask to join now."""
        async with self.uow as uow:
            await self._expire()
            rows, total = await uow.directory.search(
                filter, page, ids, viewer=viewer.person_id
            )
            collective_ids = [row.id for row in rows]
            memberships: dict[UUID, bool] = {}
            onboardings: dict[UUID, OnboardingORM] = {}
            cooldowns: dict[UUID, datetime] = {}
            if viewer.person_id is not None:
                memberships = await uow.directory.memberships(
                    viewer.person_id, collective_ids
                )
                onboardings = await uow.directory.open_onboardings(
                    viewer.person_id, collective_ids
                )
                cooldowns = await uow.directory.cooldowns(
                    viewer.person_id, collective_ids, settings.ONBOARDING_COOLDOWN_DAYS
                )
            await uow.commit()
        await self._changes.tell()
        items: list[CollectiveCardDTO] = []
        for row in rows:
            relation = _relation(
                viewer.person_id,
                row.principal_id,
                memberships.get(row.id),
                onboardings.get(row.id),
            )
            open_ = not row.is_closed
            retry_after = cooldowns.get(row.id)
            can_request = (
                viewer.person_id is not None
                and relation == CollectiveRelation.NONE
                and row.is_verified
                and row.principal_id is not None
                and open_
                and retry_after is None
            )
            onboarding = onboardings.get(row.id)
            items.append(
                CollectiveCardDTO(
                    id=row.id,
                    name=row.name,
                    university_id=row.university_id,
                    university_name=row.university_name,
                    is_verified=row.is_verified,
                    principal_id=row.principal_id,
                    member_count=row.member_count,
                    relation=relation,
                    onboarding_id=onboarding.id if onboarding else None,
                    can_request=can_request,
                    retry_after=retry_after,
                )
            )
        return PageDTO(
            items=items,
            pagination=PaginationDTO(page=page.page, limit=page.limit, total=total),
        )

    async def card(
        self, viewer: ProfileViewerDTO, collective_id: UUID
    ) -> CollectiveCardDTO:
        page = await self.directory(
            viewer, CollectiveDirectoryFilterDTO(), PageParamDTO(0, 1), [collective_id]
        )
        if not page.items:
            raise CollectiveNotExistsException()
        return page.items[0]


def _person(viewer: ProfileViewerDTO) -> UUID:
    if viewer.person_id is None:
        raise PersonRequiredException()
    return viewer.person_id


def _name(surname: str, name: str) -> str:
    return f"{surname} {name}".strip()


def _entry(entry: OnboardingEntryORM) -> OnboardingEntryDTO:
    return OnboardingEntryDTO(
        id=entry.id,
        kind=OnboardingEntryKind(entry.kind),
        author_side=OnboardingSide(entry.author_side),
        author_person_id=entry.author_person_id,
        body=entry.body,
        created_at=entry.created_at,
    )


def _relation(
    viewer: UUID | None,
    principal: UUID | None,
    active: bool | None,
    onboarding: OnboardingORM | None,
) -> CollectiveRelation:
    if viewer is None:
        return CollectiveRelation.NONE
    if principal == viewer:
        return CollectiveRelation.PRINCIPAL
    if active is True:
        return CollectiveRelation.MEMBER
    if active is False:
        return CollectiveRelation.FORMER
    if onboarding is not None:
        return (
            CollectiveRelation.REQUESTED
            if onboarding.status == OnboardingStatus.REQUESTED.value
            else CollectiveRelation.INVITED
        )
    return CollectiveRelation.NONE
