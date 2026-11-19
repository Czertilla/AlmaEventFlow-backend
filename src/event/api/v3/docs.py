from copy import deepcopy
from typing import Any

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


def merged(*parts: OpenAPIResponseType) -> OpenAPIResponseType:
    """Responses of one status code keep the examples of every part."""
    result: OpenAPIResponseType = {}
    for part in parts:
        for status_code, response in part.items():
            if status_code not in result:
                result[status_code] = deepcopy(response)
                continue
            content: dict[str, Any] = result[status_code].setdefault("content", {})
            examples = content.setdefault("application/json", {}).setdefault(
                "examples", {}
            )
            examples.update(
                response.get("content", {})
                .get("application/json", {})
                .get("examples", {})
            )
            result[status_code]["description"] = ", ".join(sorted(examples))
    return result


_FOUND = codes(404, ErrorCode.ONBOARDING_NOT_FOUND)
_LIMITED = codes(429, ErrorCode.TOO_MANY_REQUESTS)

DIRECTORY_ERRORS = merged(auth_responses())
CARD_ERRORS = merged(auth_responses(), codes(404, ErrorCode.COLLECTIVE_NOT_FOUND))
REQUEST_ERRORS = merged(
    auth_responses(),
    codes(403, ErrorCode.ATTACHED_PERSON_REQUIRED),
    codes(404, ErrorCode.COLLECTIVE_NOT_FOUND),
    codes(
        409,
        ErrorCode.ONBOARDING_ALREADY_MEMBER,
        ErrorCode.ONBOARDING_ALREADY_OPEN,
        ErrorCode.ONBOARDING_UNAVAILABLE,
        ErrorCode.ONBOARDING_COOLDOWN,
    ),
    _LIMITED,
)
INVITE_ERRORS = merged(
    REQUEST_ERRORS,
    codes(
        403,
        ErrorCode.NOT_COLLECTIVE_PRINCIPAL,
        ErrorCode.COLLECTIVE_NOT_VERIFIED,
    ),
    codes(404, ErrorCode.PERSON_NOT_FOUND),
    codes(503, ErrorCode.PROFILE_SERVICE_UNAVAILABLE),
)
READ_ERRORS = merged(auth_responses(), _FOUND)
DECISION_ERRORS = merged(
    READ_ERRORS,
    codes(403, ErrorCode.COLLECTIVE_NOT_VERIFIED),
    codes(409, ErrorCode.ONBOARDING_CLOSED, ErrorCode.ONBOARDING_NOT_YOUR_TURN),
)
MESSAGE_ERRORS = merged(
    READ_ERRORS,
    codes(409, ErrorCode.ONBOARDING_CLOSED, ErrorCode.ONBOARDING_NOT_YOUR_TURN),
    _LIMITED,
)
REPORT_ERRORS = merged(
    READ_ERRORS,
    codes(
        409, ErrorCode.ONBOARDING_NOT_YOUR_TURN, ErrorCode.ONBOARDING_ALREADY_REPORTED
    ),
)
INTAKE_ERRORS = merged(
    auth_responses(),
    codes(403, ErrorCode.NOT_COLLECTIVE_PRINCIPAL),
    codes(404, ErrorCode.COLLECTIVE_NOT_FOUND),
)
PERSON_INTAKE_ERRORS = merged(
    auth_responses(), codes(403, ErrorCode.ATTACHED_PERSON_REQUIRED)
)
TICKET_ERRORS = PERSON_INTAKE_ERRORS
STREAM_ERRORS = codes(401, ErrorCode.LIVE_TICKET_INVALID)
