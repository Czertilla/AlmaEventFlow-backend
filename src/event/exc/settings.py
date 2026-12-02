from fastapi import status

from core.schema.error import ErrorCode
from core.utils.exc.http import VancedHTTPException


class CollectiveSettingsInvalidException(VancedHTTPException):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    detail = ErrorCode.COLLECTIVE_SETTINGS_INVALID


class PresetNotFoundException(VancedHTTPException):
    status_code = status.HTTP_404_NOT_FOUND
    detail = ErrorCode.PRESET_NOT_FOUND


class PresetLimitReachedException(VancedHTTPException):
    status_code = status.HTTP_409_CONFLICT
    detail = ErrorCode.PRESET_LIMIT_REACHED


class PresetNotYoursException(VancedHTTPException):
    status_code = status.HTTP_403_FORBIDDEN
    detail = ErrorCode.PRESET_NOT_YOURS


class PresetOfficialAdminOnlyException(VancedHTTPException):
    status_code = status.HTTP_403_FORBIDDEN
    detail = ErrorCode.PRESET_OFFICIAL_ADMIN_ONLY


class PresetLeadersOnlyException(VancedHTTPException):
    status_code = status.HTTP_403_FORBIDDEN
    detail = ErrorCode.PRESET_LEADERS_ONLY


class ReminderCooldownException(VancedHTTPException):
    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    detail = ErrorCode.REMINDER_COOLDOWN


class RosterCursorInvalidException(VancedHTTPException):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    detail = ErrorCode.ROSTER_CURSOR_INVALID
