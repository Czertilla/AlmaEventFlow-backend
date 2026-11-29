from datetime import UTC, datetime, timedelta
from uuid import uuid4

from core.enum.notify import (
    DeliveryStatus,
    NotificationCategory,
    NotificationType,
    TransportTypeEnum,
)
from core.schema.message.notify import NotificationRequest
from notify.config.settings import settings
from notify.models.delivery import NotificationDeliveryORM
from notify.models.notification import NotificationORM
from notify.models.outbox import OutboxEventORM
from notify.models.recipient import NotificationRecipientORM
from notify.service.dispatch import NotificationService
from notify.service.reenqueue import RetryReenqueueService
from notify.uow.notify import NotifyUOW
from notify.uow.outbox import RetryUOW


def _email_request(user_ids) -> NotificationRequest:
    return NotificationRequest(
        user_ids=user_ids,
        title="Subject",
        body="Body",
        transports=[TransportTypeEnum.email],
        type=NotificationType.security_login,
    )


async def test_thirty_recipients_one_email_batch(sessionmaker_, seed):
    user_ids = await seed.accounts(30)
    await NotificationService(NotifyUOW(sessionmaker_)).dispatch(
        _email_request(user_ids)
    )

    assert await seed.count(NotificationDeliveryORM) == 30
    outbox = await seed.all(OutboxEventORM)
    assert len(outbox) == 1
    assert len(outbox[0].payload["delivery_ids"]) == 30
    assert outbox[0].payload["transport"] == TransportTypeEnum.email.value


async def test_seventy_recipients_split_into_two_batches(
    sessionmaker_, seed, monkeypatch
):
    monkeypatch.setattr(settings, "EMAIL_DELIVERY_BATCH_SIZE", 50)
    user_ids = await seed.accounts(70)
    await NotificationService(NotifyUOW(sessionmaker_)).dispatch(
        _email_request(user_ids)
    )

    assert await seed.count(NotificationDeliveryORM) == 70
    outbox = await seed.all(OutboxEventORM)
    assert len(outbox) == 2
    sizes = sorted(len(row.payload["delivery_ids"]) for row in outbox)
    assert sizes == [20, 50]


async def test_duplicate_request_is_idempotent(sessionmaker_, seed):
    user_ids = await seed.accounts(5)
    request = _email_request(user_ids)
    service = NotificationService(NotifyUOW(sessionmaker_))

    await service.dispatch(request)
    await NotificationService(NotifyUOW(sessionmaker_)).dispatch(request)

    assert await seed.count(NotificationORM) == 1
    assert await seed.count(NotificationDeliveryORM) == 5
    assert await seed.count(OutboxEventORM) == 1


async def test_person_ids_resolved_to_users(sessionmaker_, seed):
    pairs = await seed.accounts_with_persons(3)
    request = NotificationRequest(
        person_ids=[person_id for _, person_id in pairs],
        title="Subject",
        transports=[TransportTypeEnum.email],
        type=NotificationType.security_login,
    )
    await NotificationService(NotifyUOW(sessionmaker_)).dispatch(request)

    recipients = await seed.all(NotificationRecipientORM)
    assert {r.user_id for r in recipients} == {
        user_id for user_id, _ in pairs
    }
    assert await seed.count(NotificationDeliveryORM) == 3


async def test_unresolvable_person_is_dropped(sessionmaker_, seed):
    known = await seed.accounts_with_persons(1)
    request = NotificationRequest(
        person_ids=[known[0][1], uuid4()],
        title="Subject",
        transports=[TransportTypeEnum.email],
        type=NotificationType.security_login,
    )
    await NotificationService(NotifyUOW(sessionmaker_)).dispatch(request)

    recipients = await seed.all(NotificationRecipientORM)
    assert {r.user_id for r in recipients} == {known[0][0]}


async def test_retry_due_delivery_is_reenqueued(sessionmaker_, seed):
    (user_id,) = await seed.accounts(1)
    async with sessionmaker_() as session:
        notification = NotificationORM(
            event_id=uuid4(),
            category=NotificationCategory.system,
            title="t",
            body="b",
            data={},
        )
        session.add(notification)
        await session.flush()
        recipient = NotificationRecipientORM(
            notification_id=notification.id, user_id=user_id
        )
        session.add(recipient)
        await session.flush()
        session.add(
            NotificationDeliveryORM(
                notification_id=notification.id,
                recipient_id=recipient.id,
                user_id=user_id,
                transport=TransportTypeEnum.email,
                status=DeliveryStatus.retry_scheduled,
                attempts=1,
                max_attempts=5,
                next_attempt_at=datetime.now(UTC)
                - timedelta(minutes=5),
            )
        )
        await session.commit()

    moved = await RetryReenqueueService(RetryUOW(sessionmaker_)).reenqueue_due()

    assert moved == 1
    deliveries = await seed.all(NotificationDeliveryORM)
    assert deliveries[0].status == DeliveryStatus.pending
    assert deliveries[0].next_attempt_at is None
    outbox = await seed.all(OutboxEventORM)
    assert len(outbox) == 1
    assert outbox[0].payload["delivery_ids"] == [str(deliveries[0].id)]


async def _seed_client_retry(sessionmaker_, user_id, *, client_active):
    from notify.models.client import ClientORM

    async with sessionmaker_() as session:
        notification = NotificationORM(
            event_id=uuid4(),
            category=NotificationCategory.system,
            title="t",
            body="b",
            data={},
        )
        client = ClientORM(
            user_id=user_id,
            transport=TransportTypeEnum.telegram,
            endpoint="12345",
            is_active=client_active,
        )
        session.add_all([notification, client])
        await session.flush()
        recipient = NotificationRecipientORM(
            notification_id=notification.id, user_id=user_id
        )
        session.add(recipient)
        await session.flush()
        session.add(
            NotificationDeliveryORM(
                notification_id=notification.id,
                recipient_id=recipient.id,
                user_id=user_id,
                transport=TransportTypeEnum.telegram,
                client_id=client.id,
                status=DeliveryStatus.retry_scheduled,
                attempts=1,
                max_attempts=5,
                next_attempt_at=datetime.now(UTC) - timedelta(minutes=5),
            )
        )
        await session.commit()


async def test_retry_of_a_client_delivery_keeps_its_client(sessionmaker_, seed):
    (user_id,) = await seed.accounts(1)
    await _seed_client_retry(sessionmaker_, user_id, client_active=True)

    moved = await RetryReenqueueService(RetryUOW(sessionmaker_)).reenqueue_due()

    assert moved == 1
    (delivery,) = await seed.all(NotificationDeliveryORM)
    assert delivery.status == DeliveryStatus.pending
    (row,) = await seed.all(OutboxEventORM)
    assert row.payload["items"][0]["chat_id"] == "12345"


async def test_retry_of_a_delivery_whose_client_is_gone_fails_alone(
    sessionmaker_, seed
):
    (user_id,) = await seed.accounts(1)
    await _seed_client_retry(sessionmaker_, user_id, client_active=False)

    moved = await RetryReenqueueService(RetryUOW(sessionmaker_)).reenqueue_due()

    assert moved == 0
    (delivery,) = await seed.all(NotificationDeliveryORM)
    assert delivery.status == DeliveryStatus.failed
    assert delivery.last_error == "address_unresolved"
    assert await seed.count(OutboxEventORM) == 0


async def _fallback(sessionmaker_, user_id, value: bool) -> None:
    from notify.models.preference import NotificationSettingsORM

    async with sessionmaker_() as session:
        session.add(NotificationSettingsORM(user_id=user_id, fallback_email=value))
        await session.commit()


async def test_email_fallback_when_no_enabled_channel_delivers(sessionmaker_, seed):
    reached, silent = await seed.accounts(2)
    await _fallback(sessionmaker_, reached, True)
    await _fallback(sessionmaker_, silent, False)

    await NotificationService(NotifyUOW(sessionmaker_)).dispatch(
        NotificationRequest(user_ids=[reached, silent], title="Subject")
    )

    deliveries = await seed.all(NotificationDeliveryORM)
    assert [(d.user_id, d.transport) for d in deliveries] == [
        (reached, TransportTypeEnum.email)
    ]
    notification = (await seed.all(NotificationORM))[0]
    assert notification.type_key == NotificationType.other


async def test_type_is_taken_from_the_kind(sessionmaker_, seed):
    user_ids = await seed.accounts(1)

    await NotificationService(NotifyUOW(sessionmaker_)).dispatch(
        NotificationRequest(
            user_ids=user_ids,
            title="Subject",
            data={"kind": "account_link_changed"},
        )
    )

    notification = (await seed.all(NotificationORM))[0]
    assert notification.type_key == NotificationType.account_link
    deliveries = await seed.all(NotificationDeliveryORM)
    assert [d.transport for d in deliveries] == [TransportTypeEnum.email]


async def test_a_blocked_bot_breaks_the_channel_until_it_is_linked_again(
    sessionmaker_, seed
):
    from core.enum.notify import ChannelState
    from core.schema.message.notify import DeliveryResult
    from notify.dto.client import ClientCreateDTO
    from notify.service.client import ClientService
    from notify.service.delivery import DeliveryService
    from notify.service.preference import PreferenceService
    from notify.uow.client import ClientUOW
    from notify.uow.delivery import DeliveryResultUOW
    from notify.uow.preference import PreferenceUOW

    (user_id,) = await seed.accounts(1)
    await _seed_client_retry(sessionmaker_, user_id, client_active=True)
    (delivery,) = await seed.all(NotificationDeliveryORM)

    await DeliveryService(DeliveryResultUOW(sessionmaker_)).apply_result(
        DeliveryResult(
            delivery_id=delivery.id, status=DeliveryStatus.failed, error="forbidden"
        )
    )
    broken = await PreferenceService(PreferenceUOW(sessionmaker_)).channel_issues(
        user_id
    )
    matrix = await PreferenceService(PreferenceUOW(sessionmaker_)).get_matrix(user_id)
    await NotificationService(NotifyUOW(sessionmaker_)).dispatch(
        NotificationRequest(
            user_ids=[user_id],
            title="t",
            transports=[TransportTypeEnum.telegram],
            type=NotificationType.collective_membership,
        )
    )
    await ClientService(ClientUOW(sessionmaker_)).register(
        user_id,
        ClientCreateDTO(
            transport=TransportTypeEnum.telegram,
            endpoint="12345",
            payload={"chat_id": "12345"},
        ),
    )
    fixed = await PreferenceService(PreferenceUOW(sessionmaker_)).channel_issues(
        user_id
    )

    assert [(c.transport, c.state) for c in broken] == [
        (TransportTypeEnum.telegram, ChannelState.broken)
    ]
    states = {c.transport: c.state for c in matrix.channels}
    assert states[TransportTypeEnum.telegram] == ChannelState.broken
    assert await seed.count(NotificationDeliveryORM) == 1
    assert fixed == []
