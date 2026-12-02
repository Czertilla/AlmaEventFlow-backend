from core.schema.error import ErrorCode, OpenAPIResponseType, auth_responses
from event.api.v3.docs import codes, merged


def responses(*parts: OpenAPIResponseType) -> OpenAPIResponseType:
    return merged(auth_responses(), *parts)


SETTINGS_READ = responses(
    codes(403, ErrorCode.NOT_COLLECTIVE_MEMBER),
    codes(404, ErrorCode.COLLECTIVE_NOT_FOUND),
)
ROSTER_READ = merged(SETTINGS_READ, codes(422, ErrorCode.ROSTER_CURSOR_INVALID))
SETTINGS_WRITE = responses(
    codes(403, ErrorCode.NOT_COLLECTIVE_PRINCIPAL, ErrorCode.NOT_COLLECTIVE_MEMBER),
    codes(404, ErrorCode.COLLECTIVE_NOT_FOUND),
    codes(422, ErrorCode.COLLECTIVE_SETTINGS_INVALID),
)
SETTINGS_HISTORY = responses(
    codes(403, ErrorCode.NOT_COLLECTIVE_PRINCIPAL, ErrorCode.NOT_COLLECTIVE_MEMBER),
    codes(404, ErrorCode.COLLECTIVE_NOT_FOUND),
)
PRESET_APPLY = merged(SETTINGS_WRITE, codes(404, ErrorCode.PRESET_NOT_FOUND))
PRESET_READ = responses(codes(404, ErrorCode.PRESET_NOT_FOUND))
PRESET_CREATE = responses(
    codes(403, ErrorCode.PRESET_LEADERS_ONLY),
    codes(409, ErrorCode.PRESET_LIMIT_REACHED),
    codes(422, ErrorCode.COLLECTIVE_SETTINGS_INVALID),
)
PRESET_CHANGE = responses(
    codes(403, ErrorCode.PRESET_NOT_YOURS, ErrorCode.PRESET_OFFICIAL_ADMIN_ONLY),
    codes(404, ErrorCode.PRESET_NOT_FOUND),
    codes(422, ErrorCode.COLLECTIVE_SETTINGS_INVALID),
)
REMINDER_READ = responses(
    codes(403, ErrorCode.NOT_COLLECTIVE_PRINCIPAL),
    codes(404, ErrorCode.COLLECTIVE_NOT_FOUND),
)
REMINDER_SEND = merged(REMINDER_READ, codes(429, ErrorCode.REMINDER_COOLDOWN))
