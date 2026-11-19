from enum import StrEnum


class PersonLinkSource(StrEnum):
    OWN_PROFILE = "own_profile"
    INVITE = "invite"
    ADMIN = "admin"
    PERSON_DELETED = "person_deleted"
    BOOTSTRAP = "bootstrap"


class ConsentState(StrEnum):
    """Where a member stands with the latest policy of a collective."""

    CURRENT = "current"
    CONSENT_MISSING = "consent_missing"
    CONSENT_OUTDATED = "consent_outdated"
