from core.schema.error import ErrorCode, OpenAPIResponseType, auth_responses
from event.api.v3.docs import codes, merged


def responses(*parts: OpenAPIResponseType) -> OpenAPIResponseType:
    return merged(auth_responses(), *parts)


STALE_CURSOR = codes(422, ErrorCode.ROSTER_CURSOR_INVALID)
MEMBER_READ = responses(
    codes(403, ErrorCode.NOT_COLLECTIVE_MEMBER),
    codes(404, ErrorCode.COLLECTIVE_NOT_FOUND),
)
MEMBER_PAGE = merged(MEMBER_READ, STALE_CURSOR)
PRINCIPAL_PAGE = responses(
    codes(403, ErrorCode.NOT_COLLECTIVE_PRINCIPAL),
    codes(404, ErrorCode.COLLECTIVE_NOT_FOUND),
    STALE_CURSOR,
)
EVENT_READ = responses(codes(404, ErrorCode.EVENT_NOT_FOUND))
PLACES_READ = responses(
    codes(403, ErrorCode.NOT_COLLECTIVE_MEMBER),
    codes(404, ErrorCode.PARTICIPATION_NOT_FOUND),
    STALE_CURSOR,
)
