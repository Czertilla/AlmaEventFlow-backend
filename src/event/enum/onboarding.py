from enum import StrEnum


class OnboardingStatus(StrEnum):
    REQUESTED = "requested"
    INVITED = "invited"
    ACCEPTED = "accepted"
    DECLINED = "declined"
    WITHDRAWN = "withdrawn"
    EXPIRED = "expired"
    CANCELLED = "cancelled"

    @property
    def is_open(self) -> bool:
        return self in OPEN

    @property
    def awaiting(self) -> "OnboardingSide | None":
        """The side whose answer the onboarding waits for."""
        match self:
            case OnboardingStatus.REQUESTED:
                return OnboardingSide.LEADER
            case OnboardingStatus.INVITED:
                return OnboardingSide.CANDIDATE
            case _:
                return None


OPEN = frozenset({OnboardingStatus.REQUESTED, OnboardingStatus.INVITED})


class OnboardingSide(StrEnum):
    CANDIDATE = "candidate"
    LEADER = "leader"
    SYSTEM = "system"


class OnboardingEntryKind(StrEnum):
    """A line of the feed: a message, or a decision that moved the status."""

    MESSAGE = "message"
    REQUEST = "request"
    INVITE = "invite"
    ACCEPT = "accept"
    DECLINE = "decline"
    WITHDRAW = "withdraw"
    EXPIRE = "expire"
    CANCEL = "cancel"


CLOSING: dict[OnboardingEntryKind, OnboardingStatus] = {
    OnboardingEntryKind.ACCEPT: OnboardingStatus.ACCEPTED,
    OnboardingEntryKind.DECLINE: OnboardingStatus.DECLINED,
    OnboardingEntryKind.WITHDRAW: OnboardingStatus.WITHDRAWN,
    OnboardingEntryKind.EXPIRE: OnboardingStatus.EXPIRED,
    OnboardingEntryKind.CANCEL: OnboardingStatus.CANCELLED,
}


class DirectoryOrder(StrEnum):
    """The order of the collective directory; `-` is descending."""

    NAME = "name"
    NAME_DESC = "-name"
    MEMBERS = "member_count"
    MEMBERS_DESC = "-member_count"


class CollectiveRelation(StrEnum):
    """How the viewer stands to a collective of the directory."""

    PRINCIPAL = "principal"
    MEMBER = "member"
    FORMER = "former"
    REQUESTED = "requested"
    INVITED = "invited"
    NONE = "none"
