from __future__ import annotations

from enum import StrEnum
from typing import Any

from fastapi import status
from pydantic import BaseModel


class ErrorCode(StrEnum):
    NOT_AUTHENTICATED = "NOT_AUTHENTICATED"
    INVALID_AUTHENTICATION_CREDENTIALS = "INVALID_AUTHENTICATION_CREDENTIALS"
    FORBIDDEN = "FORBIDDEN"
    REFRESH_TOKEN_MISSING = "REFRESH_TOKEN_MISSING"
    INVALID_REFRESH_TOKEN = "INVALID_REFRESH_TOKEN"
    LOGIN_BAD_CREDENTIALS = "LOGIN_BAD_CREDENTIALS"
    LOGIN_USER_NOT_VERIFIED = "LOGIN_USER_NOT_VERIFIED"

    REGISTER_USER_ALREADY_EXISTS = "REGISTER_USER_ALREADY_EXISTS"
    REGISTER_INVALID_PASSWORD = "REGISTER_INVALID_PASSWORD"
    OAUTH_NOT_AVAILABLE_EMAIL = "OAUTH_NOT_AVAILABLE_EMAIL"
    OAUTH_USER_ALREADY_EXISTS = "OAUTH_USER_ALREADY_EXISTS"
    RESET_PASSWORD_BAD_TOKEN = "RESET_PASSWORD_BAD_TOKEN"
    RESET_PASSWORD_INVALID_PASSWORD = "RESET_PASSWORD_INVALID_PASSWORD"
    VERIFY_USER_BAD_TOKEN = "VERIFY_USER_BAD_TOKEN"
    VERIFY_USER_ALREADY_VERIFIED = "VERIFY_USER_ALREADY_VERIFIED"
    UPDATE_USER_EMAIL_ALREADY_EXISTS = "UPDATE_USER_EMAIL_ALREADY_EXISTS"
    UPDATE_USER_INVALID_PASSWORD = "UPDATE_USER_INVALID_PASSWORD"

    USERNAME_ALREADY_EXISTS = "USERNAME_ALREADY_EXISTS"
    INVITE_TOKEN_INVALID = "INVITE_TOKEN_INVALID"
    INVITE_TOKEN_EXPIRED = "INVITE_TOKEN_EXPIRED"
    PERSON_ALREADY_HAS_ACCOUNT = "PERSON_ALREADY_HAS_ACCOUNT"
    INVITE_PERSON_NOT_FOUND = "INVITE_PERSON_NOT_FOUND"
    SESSION_NOT_FOUND = "SESSION_NOT_FOUND"
    INVALID_CURRENT_PASSWORD = "INVALID_CURRENT_PASSWORD"
    TELEGRAM_LINK_PERSON_REQUIRED = "TELEGRAM_LINK_PERSON_REQUIRED"
    SETTINGS_TOO_LARGE = "SETTINGS_TOO_LARGE"
    TELEGRAM_BOT_NOT_CONFIGURED = "TELEGRAM_BOT_NOT_CONFIGURED"
    TELEGRAM_AUTH_INVALID = "TELEGRAM_AUTH_INVALID"
    TELEGRAM_ACCOUNT_NOT_LINKED = "TELEGRAM_ACCOUNT_NOT_LINKED"
    USER_NOT_FOUND = "USER_NOT_FOUND"
    ACCOUNT_ALREADY_LINKED = "ACCOUNT_ALREADY_LINKED"
    PROFILE_SERVICE_UNAVAILABLE = "PROFILE_SERVICE_UNAVAILABLE"
    INVITE_SIGNING_NOT_CONFIGURED = "INVITE_SIGNING_NOT_CONFIGURED"
    ORGANIZATION_SERVICE_UNAVAILABLE = "ORGANIZATION_SERVICE_UNAVAILABLE"
    VISIBILITY_FIELD_NOT_FOUND = "VISIBILITY_FIELD_NOT_FOUND"
    VISIBILITY_NOT_CONFIGURABLE = "VISIBILITY_NOT_CONFIGURABLE"
    VISIBILITY_OUT_OF_RANGE = "VISIBILITY_OUT_OF_RANGE"
    VISIBILITY_COOLDOWN = "VISIBILITY_COOLDOWN"
    FIELD_NOT_FOUND = "FIELD_NOT_FOUND"
    FIELD_NOT_OPTIONAL = "FIELD_NOT_OPTIONAL"
    PERSONAL_DATA_UNAVAILABLE = "PERSONAL_DATA_UNAVAILABLE"
    ACCESS_REQUEST_NOT_FOUND = "ACCESS_REQUEST_NOT_FOUND"
    ACCESS_REQUEST_EXPIRED = "ACCESS_REQUEST_EXPIRED"
    ACCESS_FIELD_NOT_GRANTABLE = "ACCESS_FIELD_NOT_GRANTABLE"
    ACCESS_FIELD_NOT_REQUESTED = "ACCESS_FIELD_NOT_REQUESTED"
    ACCESS_COMMENT_LENGTH = "ACCESS_COMMENT_LENGTH"
    ACCESS_EXPIRES_OUT_OF_RANGE = "ACCESS_EXPIRES_OUT_OF_RANGE"
    GRANT_NOT_FOUND = "GRANT_NOT_FOUND"
    GRANT_STATE_CONFLICT = "GRANT_STATE_CONFLICT"
    GRANT_COOLDOWN = "GRANT_COOLDOWN"
    POLICY_NOT_FOUND = "POLICY_NOT_FOUND"
    POLICY_UNCHANGED = "POLICY_UNCHANGED"
    POLICY_OUTDATED = "POLICY_OUTDATED"
    POLICY_TEXT_MISMATCH = "POLICY_TEXT_MISMATCH"
    CONSENT_COOLDOWN = "CONSENT_COOLDOWN"
    CONSENT_NOT_GIVEN = "CONSENT_NOT_GIVEN"
    CONSENT_MISSING = "CONSENT_MISSING"
    EVENT_SERVICE_UNAVAILABLE = "EVENT_SERVICE_UNAVAILABLE"
    TOO_MANY_REQUESTS = "TOO_MANY_REQUESTS"
    PERSON_KEY_ABSENT = "PERSON_KEY_ABSENT"
    DESTROY_NOT_CONFIRMED = "DESTROY_NOT_CONFIRMED"

    ATTACHED_PERSON_REQUIRED = "ATTACHED_PERSON_REQUIRED"
    PERSON_NOT_FOUND = "PERSON_NOT_FOUND"
    PROFILE_NOT_FOUND = "PROFILE_NOT_FOUND"
    PROFILE_ALREADY_EXISTS = "PROFILE_ALREADY_EXISTS"
    ACCOUNT_LINK_OUT_OF_SYNC = "ACCOUNT_LINK_OUT_OF_SYNC"
    CONTACT_NOT_FOUND = "CONTACT_NOT_FOUND"
    DIET_NOT_FOUND = "DIET_NOT_FOUND"
    STUDENT_NOT_FOUND = "STUDENT_NOT_FOUND"
    STUDENT_ALREADY_EXISTS = "STUDENT_ALREADY_EXISTS"
    PASSPORT_NOT_FOUND = "PASSPORT_NOT_FOUND"
    PASSPORT_EXPIRE_DATE_REQUIRED = "PASSPORT_EXPIRE_DATE_REQUIRED"
    NAME_VARIANT_NOT_FOUND = "NAME_VARIANT_NOT_FOUND"
    STUDENT_DEGREE_NOT_FOUND = "STUDENT_DEGREE_NOT_FOUND"
    STUDENT_GROUP_NOT_FOUND = "STUDENT_GROUP_NOT_FOUND"
    STUDENT_DEGREE_ALREADY_EXISTS = "STUDENT_DEGREE_ALREADY_EXISTS"
    STUDENT_DEGREE_IN_USE = "STUDENT_DEGREE_IN_USE"
    STUDENT_GROUP_ALREADY_EXISTS = "STUDENT_GROUP_ALREADY_EXISTS"
    STUDENT_GROUP_IN_USE = "STUDENT_GROUP_IN_USE"
    UNABLE_TO_OVERRIDE_CONTACT_OWNERSHIP = "UNABLE_TO_OVERRIDE_CONTACT_OWNERSHIP"
    UNABLE_TO_OVERRIDE_PASSPORT_OWNERSHIP = "UNABLE_TO_OVERRIDE_PASSPORT_OWNERSHIP"

    EVENT_NOT_FOUND = "EVENT_NOT_FOUND"
    EVENT_TEMPLATE_NOT_FOUND = "EVENT_TEMPLATE_NOT_FOUND"
    PARTICIPATION_NOT_FOUND = "PARTICIPATION_NOT_FOUND"
    COLLECTIVE_NOT_FOUND = "COLLECTIVE_NOT_FOUND"
    STAGE_NOT_FOUND = "STAGE_NOT_FOUND"
    REWARD_NOT_FOUND = "REWARD_NOT_FOUND"
    LINK_NOT_FOUND = "LINK_NOT_FOUND"
    ROLE_NOT_FOUND = "ROLE_NOT_FOUND"
    MEMBER_NOT_FOUND = "MEMBER_NOT_FOUND"
    ATTENDANCE_NOT_FOUND = "ATTENDANCE_NOT_FOUND"
    NOT_COLLECTIVE_PRINCIPAL = "NOT_COLLECTIVE_PRINCIPAL"
    NOT_COLLECTIVE_MEMBER = "NOT_COLLECTIVE_MEMBER"
    COLLECTIVE_NOT_VERIFIED = "COLLECTIVE_NOT_VERIFIED"
    COLLECTIVE_NOT_PARTICIPATING = "COLLECTIVE_NOT_PARTICIPATING"
    EVENT_ACTIVE_REQUIRES_DATE = "EVENT_ACTIVE_REQUIRES_DATE"
    NOT_MEMBER_PERSON = "NOT_MEMBER_PERSON"
    ATTENDANCE_ALREADY_VERIFIED = "ATTENDANCE_ALREADY_VERIFIED"
    CALENDAR_SUBSCRIPTION_NOT_FOUND = "CALENDAR_SUBSCRIPTION_NOT_FOUND"
    ONBOARDING_NOT_FOUND = "ONBOARDING_NOT_FOUND"
    ONBOARDING_ALREADY_MEMBER = "ONBOARDING_ALREADY_MEMBER"
    ONBOARDING_ALREADY_OPEN = "ONBOARDING_ALREADY_OPEN"
    ONBOARDING_UNAVAILABLE = "ONBOARDING_UNAVAILABLE"
    ONBOARDING_COOLDOWN = "ONBOARDING_COOLDOWN"
    ONBOARDING_CLOSED = "ONBOARDING_CLOSED"
    ONBOARDING_NOT_YOUR_TURN = "ONBOARDING_NOT_YOUR_TURN"
    ONBOARDING_ALREADY_REPORTED = "ONBOARDING_ALREADY_REPORTED"
    LIVE_TICKET_INVALID = "LIVE_TICKET_INVALID"
    COLLECTIVE_SETTINGS_INVALID = "COLLECTIVE_SETTINGS_INVALID"
    ROSTER_CURSOR_INVALID = "ROSTER_CURSOR_INVALID"
    PRESET_NOT_FOUND = "PRESET_NOT_FOUND"
    PRESET_LIMIT_REACHED = "PRESET_LIMIT_REACHED"
    PRESET_NOT_YOURS = "PRESET_NOT_YOURS"
    PRESET_LEADERS_ONLY = "PRESET_LEADERS_ONLY"
    PRESET_OFFICIAL_ADMIN_ONLY = "PRESET_OFFICIAL_ADMIN_ONLY"
    REMINDER_COOLDOWN = "REMINDER_COOLDOWN"

    UNIVERSITY_NOT_FOUND = "UNIVERSITY_NOT_FOUND"
    UNIVERSITY_HAS_FACULTIES = "UNIVERSITY_HAS_FACULTIES"
    FACULTY_NOT_FOUND = "FACULTY_NOT_FOUND"
    ORGANIZATION_NOT_FOUND = "ORGANIZATION_NOT_FOUND"
    ADDRESS_NOT_FOUND = "ADDRESS_NOT_FOUND"

    LOCATION_NOT_FOUND = "LOCATION_NOT_FOUND"
    CITY_NOT_FOUND = "CITY_NOT_FOUND"

    NOTIFY_CLIENT_NOT_FOUND = "NOTIFY_CLIENT_NOT_FOUND"
    NOTIFY_TRANSPORT_NOT_SUPPORTED = "NOTIFY_TRANSPORT_NOT_SUPPORTED"
    NOTIFY_TRANSPORT_REQUIRES_CLIENT = "NOTIFY_TRANSPORT_REQUIRES_CLIENT"
    WEBPUSH_CLIENT_INVALID = "WEBPUSH_CLIENT_INVALID"
    WEBPUSH_NOT_CONFIGURED = "WEBPUSH_NOT_CONFIGURED"
    TELEGRAM_CLIENT_INVALID = "TELEGRAM_CLIENT_INVALID"
    NOTIFY_TYPE_UNKNOWN = "NOTIFY_TYPE_UNKNOWN"
    NOTIFY_TYPE_WITHOUT_CHANNEL = "NOTIFY_TYPE_WITHOUT_CHANNEL"
    NOTIFY_TYPE_WITHOUT_CONNECTED_CHANNEL = "NOTIFY_TYPE_WITHOUT_CONNECTED_CHANNEL"


class ErrorModel(BaseModel):
    detail: str | dict[str, str]


OpenAPIResponseType = dict[int, dict[str, Any]]


def _example_dict(
    code: ErrorCode, summary: str = "",
) -> dict[str, Any]:
    return {
        "summary": summary or code.value,
        "value": {"detail": code.value},
    }


def error_response(
    status_code: int,
    description: str,
    examples: dict[ErrorCode, dict[str, Any]] | None = None,
) -> OpenAPIResponseType:
    content: dict[str, Any] = {
        "application/json": {
            "schema": {"$ref": "#/components/schemas/ErrorModel"},
        }
    }
    if examples:
        content["application/json"]["examples"] = {
            code.value: _example_dict(code, examples[code].get("summary", ""))
            for code in examples
        }
    return {status_code: {"description": description, "content": content}}


_ENTITY_MAP: dict[str, ErrorCode] = {
    "event": ErrorCode.EVENT_NOT_FOUND,
    "participation": ErrorCode.PARTICIPATION_NOT_FOUND,
    "collective": ErrorCode.COLLECTIVE_NOT_FOUND,
    "stage": ErrorCode.STAGE_NOT_FOUND,
    "reward": ErrorCode.REWARD_NOT_FOUND,
    "link": ErrorCode.LINK_NOT_FOUND,
    "role": ErrorCode.ROLE_NOT_FOUND,
    "member": ErrorCode.MEMBER_NOT_FOUND,
    "attendance": ErrorCode.ATTENDANCE_NOT_FOUND,
    "person": ErrorCode.PERSON_NOT_FOUND,
    "profile": ErrorCode.PROFILE_NOT_FOUND,
    "contact": ErrorCode.CONTACT_NOT_FOUND,
    "diet": ErrorCode.DIET_NOT_FOUND,
    "student": ErrorCode.STUDENT_NOT_FOUND,
    "passport": ErrorCode.PASSPORT_NOT_FOUND,
    "name_variant": ErrorCode.NAME_VARIANT_NOT_FOUND,
    "student_degree": ErrorCode.STUDENT_DEGREE_NOT_FOUND,
    "student_group": ErrorCode.STUDENT_GROUP_NOT_FOUND,
    "university": ErrorCode.UNIVERSITY_NOT_FOUND,
    "organization": ErrorCode.ORGANIZATION_NOT_FOUND,
    "faculty": ErrorCode.FACULTY_NOT_FOUND,
    "location": ErrorCode.LOCATION_NOT_FOUND,
    "address": ErrorCode.ADDRESS_NOT_FOUND,
    "city": ErrorCode.CITY_NOT_FOUND,
}


def entity_not_found_responses(entity_name: str) -> OpenAPIResponseType:
    code = _ENTITY_MAP.get(entity_name)
    if code is None:
        return not_found_response(ErrorCode(entity_name.upper() + "_NOT_FOUND"))
    return not_found_response(code)


def not_found_response(code: ErrorCode) -> OpenAPIResponseType:
    return {
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorModel,
            "description": code.value,
            "content": {
                "application/json": {
                    "examples": {
                        code.value: _example_dict(code),
                    }
                }
            },
        }
    }


def auth_responses() -> OpenAPIResponseType:
    invalid_credentials = ErrorCode.INVALID_AUTHENTICATION_CREDENTIALS
    return {
        status.HTTP_401_UNAUTHORIZED: {
            "model": ErrorModel,
            "description": "Missing or invalid authentication token",
            "content": {
                "application/json": {
                    "examples": {
                        ErrorCode.NOT_AUTHENTICATED.value: _example_dict(
                            ErrorCode.NOT_AUTHENTICATED,
                            "Missing or invalid authentication token",
                        ),
                        invalid_credentials.value: _example_dict(
                            invalid_credentials,
                            "Token decode failed",
                        ),
                    }
                }
            },
        },
        status.HTTP_403_FORBIDDEN: {
            "model": ErrorModel,
            "description": "Insufficient permissions",
            "content": {
                "application/json": {
                    "examples": {
                        ErrorCode.FORBIDDEN.value: _example_dict(
                            ErrorCode.FORBIDDEN,
                            "Not superuser or not verified",
                        ),
                    }
                }
            },
        },
    }


def detail_response(status_code: int, code: ErrorCode) -> OpenAPIResponseType:
    return {
        status_code: {
            "model": ErrorModel,
            "description": code.value,
            "content": {
                "application/json": {
                    "examples": {
                        code.value: _example_dict(code),
                    }
                }
            },
        }
    }


def detail_400(code: ErrorCode) -> OpenAPIResponseType:
    return detail_response(status.HTTP_400_BAD_REQUEST, code)


def detail_401(code: ErrorCode) -> OpenAPIResponseType:
    return detail_response(status.HTTP_401_UNAUTHORIZED, code)


def detail_403(code: ErrorCode) -> OpenAPIResponseType:
    return detail_response(status.HTTP_403_FORBIDDEN, code)


def detail_404(code: ErrorCode) -> OpenAPIResponseType:
    return detail_response(status.HTTP_404_NOT_FOUND, code)


def detail_409(code: ErrorCode) -> OpenAPIResponseType:
    return detail_response(status.HTTP_409_CONFLICT, code)
