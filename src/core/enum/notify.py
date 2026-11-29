from enum import StrEnum, auto


class ChannelFamily(StrEnum):
    """How a channel reaches the person: one email address, push to the devices,
    or a messenger platform reached through the bot."""

    email = auto()
    push = auto()
    messenger = auto()


class ChannelState(StrEnum):
    connected = auto()
    not_connected = auto()
    broken = auto()


class TransportTypeEnum(StrEnum):
    """Notification delivery transport. Shared by the notify service, producers
    and the frontend (via OpenAPI)."""

    email = auto()
    webpush = auto()
    telegram = auto()
    mobile = auto()
    realtime = auto()


class NotificationCategory(StrEnum):
    """Notification category, carried in ``NotificationRequest`` and usable for
    template selection and future per-category preferences."""

    general = auto()
    event = auto()
    attendance = auto()
    system = auto()


class NotificationType(StrEnum):
    """Kind of notification a user sets channels for. ``other`` takes every
    notification without a type of its own; a new type starts as a copy of it."""

    security_login = "security.login"
    account_link = "account.link"
    data_changed = "data.changed"
    data_access = "data.access"
    access_request = "access.request"
    collective_policy = "collective.policy"
    collective_onboarding = "collective.onboarding"
    collective_membership = "collective.membership"
    event_attendance = "event.attendance"
    collective_reminder = "collective.reminder"
    other = "other"


KIND_TYPES: dict[str, NotificationType] = {
    "account_link_changed": NotificationType.account_link,
    "key_destroyed": NotificationType.data_changed,
    "visibility_widened": NotificationType.data_changed,
    "sensitive_access": NotificationType.data_access,
    "consent_read": NotificationType.data_access,
    "consent_export": NotificationType.data_access,
    "access_request": NotificationType.access_request,
    "access_export": NotificationType.access_request,
    "collective_policy": NotificationType.collective_policy,
    "onboarding": NotificationType.collective_onboarding,
    "member_returned": NotificationType.collective_membership,
    "collective_leader_changed": NotificationType.collective_membership,
    "collective_reminder": NotificationType.collective_reminder,
}


class DeliveryStatus(StrEnum):
    """Lifecycle of a single ``notification_delivery`` row.

    ``pending`` — created, awaiting publication/handling. ``retry_scheduled`` —
    temporary error, eligible for another attempt. Terminal states never
    transition further: ``sent`` (handed to provider), ``delivered``
    (provider-confirmed), ``failed`` (permanent error), ``skipped`` (inactive
    endpoint / suppressed), ``expired`` (past ``expires_at``), ``cancelled``."""

    pending = auto()
    retry_scheduled = auto()
    sent = auto()
    delivered = auto()
    failed = auto()
    skipped = auto()
    expired = auto()
    cancelled = auto()

    @classmethod
    def terminal(cls) -> frozenset["DeliveryStatus"]:
        """Statuses a delivery never leaves; consumers skip these on redelivery."""
        return frozenset(
            {
                cls.sent,
                cls.delivered,
                cls.failed,
                cls.skipped,
                cls.expired,
                cls.cancelled,
            }
        )


class OutboxStatus(StrEnum):
    """Lifecycle of an ``outbox_event`` row processed by the outbox publisher."""

    pending = auto()
    published = auto()
    failed = auto()
