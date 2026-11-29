from enum import StrEnum

from core.utils.enum.prefix import prefix


@prefix("rpc.user.")
class UserRPC(StrEnum):
    RESOLVE_USER_ID = "resolve-user-id"
    LINK_TELEGRAM_OAUTH = "link-telegram-oauth"
    UNLINK_TELEGRAM_OAUTH = "unlink-telegram-oauth"


@prefix("rpc.org.")
class OrgRPC(StrEnum):
    RESOLVE_UNIVERSITY = "resolve-university"
    RESOLVE_FACULTY = "resolve-faculty"
    RESOLVE_ORGANIZATION = "resolve-organization"
    GET_ORGANIZATION = "get-organization"


@prefix("rpc.profile.")
class ProfileRPC(StrEnum):
    LINK_ACCOUNT = "link-account"
    CONSENT_TODO = "consent-todo"
    PERSON_ACCOUNTS = "person-accounts"
    ONBOARDING_CONSENT = "onboarding-consent"
    COLLECTIVE_PENDING = "collective-pending"


@prefix("rpc.event.")
class EventRPC(StrEnum):
    MY_COLLECTIVES = "my-collectives"
    MY_MEMBERSHIPS = "my-memberships"
    MY_ATTENDANCE = "my-attendance"
    PATCH_MY_ATTENDANCE = "patch-my-attendance"
    SHARED_COLLECTIVE_SUBJECTS = "shared-collective-subjects"
    COLLECTIVE_PRINCIPAL_CHECK = "collective-principal-check"
    COLLECTIVE_ACTIVE_MEMBERS = "collective-active-members"


@prefix("rpc.notify.")
class NotifyRPC(StrEnum):
    REGISTER_CLIENT = "register-client"
    DEREGISTER_CLIENT = "deregister-client"
    GET_PREFERENCES = "get-preferences"
    SET_PREFERENCES = "set-preferences"
    CHANNEL_ISSUES = "channel-issues"
