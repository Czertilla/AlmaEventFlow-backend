from profile.api.v2.docs import merged

from core.schema.error import (
    ErrorCode,
    OpenAPIResponseType,
    auth_responses,
    error_response,
)


def codes(status_code: int, *values: ErrorCode) -> OpenAPIResponseType:
    return error_response(
        status_code,
        ", ".join(code.value for code in values),
        {code: {} for code in values},
    )


_EVENT = codes(503, ErrorCode.EVENT_SERVICE_UNAVAILABLE)
_LEAD = codes(
    403, ErrorCode.NOT_COLLECTIVE_PRINCIPAL, ErrorCode.COLLECTIVE_NOT_VERIFIED
)
_LIMITED = codes(429, ErrorCode.TOO_MANY_REQUESTS)
_MEMBER = codes(403, ErrorCode.NOT_COLLECTIVE_MEMBER)

POLICY_READ_ERRORS = merged(
    auth_responses(),
    codes(
        403,
        ErrorCode.NOT_COLLECTIVE_MEMBER,
        ErrorCode.NOT_COLLECTIVE_PRINCIPAL,
        ErrorCode.COLLECTIVE_NOT_VERIFIED,
    ),
    _EVENT,
)
POLICY_CREATE_ERRORS = merged(
    auth_responses(),
    _LEAD,
    codes(409, ErrorCode.POLICY_UNCHANGED),
    codes(422, ErrorCode.ACCESS_FIELD_NOT_GRANTABLE, ErrorCode.ACCESS_COMMENT_LENGTH),
    _LIMITED,
    _EVENT,
)
CONSENT_STATE_ERRORS = merged(
    auth_responses(), _MEMBER, codes(404, ErrorCode.POLICY_NOT_FOUND), _EVENT
)
CONSENT_CREATE_ERRORS = merged(
    CONSENT_STATE_ERRORS,
    codes(409, ErrorCode.POLICY_OUTDATED, ErrorCode.CONSENT_COOLDOWN),
    codes(422, ErrorCode.POLICY_TEXT_MISMATCH),
)
CONSENT_REVOKE_ERRORS = merged(
    auth_responses(), codes(409, ErrorCode.CONSENT_NOT_GIVEN)
)
MEMBER_DATA_ERRORS = merged(
    auth_responses(), _LEAD, codes(404, ErrorCode.PERSON_NOT_FOUND), _EVENT
)
REVEAL_ERRORS = merged(
    auth_responses(),
    codes(
        403,
        ErrorCode.NOT_COLLECTIVE_PRINCIPAL,
        ErrorCode.COLLECTIVE_NOT_VERIFIED,
        ErrorCode.CONSENT_MISSING,
    ),
    codes(404, ErrorCode.PERSON_NOT_FOUND),
    codes(422, ErrorCode.ACCESS_FIELD_NOT_REQUESTED),
    _LIMITED,
    codes(
        503, ErrorCode.EVENT_SERVICE_UNAVAILABLE, ErrorCode.PERSONAL_DATA_UNAVAILABLE
    ),
)
POLICY_EXPORT_ERRORS = merged(
    auth_responses(),
    _LEAD,
    codes(404, ErrorCode.POLICY_NOT_FOUND),
    _LIMITED,
    codes(
        503, ErrorCode.EVENT_SERVICE_UNAVAILABLE, ErrorCode.PERSONAL_DATA_UNAVAILABLE
    ),
)
