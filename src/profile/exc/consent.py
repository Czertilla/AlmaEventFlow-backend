from fastapi import status

from core.schema.error import ErrorCode
from core.utils.exc.http import VancedHTTPException


class PolicyNotFound(VancedHTTPException):
    status_code = status.HTTP_404_NOT_FOUND
    detail = ErrorCode.POLICY_NOT_FOUND


class PolicyUnchanged(VancedHTTPException):
    status_code = status.HTTP_409_CONFLICT
    detail = ErrorCode.POLICY_UNCHANGED


class PolicyOutdated(VancedHTTPException):
    status_code = status.HTTP_409_CONFLICT
    detail = ErrorCode.POLICY_OUTDATED


class PolicyTextMismatch(VancedHTTPException):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    detail = ErrorCode.POLICY_TEXT_MISMATCH


class ConsentCooldown(VancedHTTPException):
    status_code = status.HTTP_409_CONFLICT
    detail = ErrorCode.CONSENT_COOLDOWN


class ConsentNotGiven(VancedHTTPException):
    status_code = status.HTTP_409_CONFLICT
    detail = ErrorCode.CONSENT_NOT_GIVEN


class ConsentMissing(VancedHTTPException):
    status_code = status.HTTP_403_FORBIDDEN
    detail = ErrorCode.CONSENT_MISSING


class NotCollectiveMember(VancedHTTPException):
    status_code = status.HTTP_403_FORBIDDEN
    detail = ErrorCode.NOT_COLLECTIVE_MEMBER
