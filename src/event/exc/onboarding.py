from fastapi import status

from core.schema.error import ErrorCode
from core.utils.exc.http import VancedHTTPException


class OnboardingNotFoundException(VancedHTTPException):
    status_code = status.HTTP_404_NOT_FOUND
    detail = ErrorCode.ONBOARDING_NOT_FOUND


class OnboardingAlreadyMemberException(VancedHTTPException):
    status_code = status.HTTP_409_CONFLICT
    detail = ErrorCode.ONBOARDING_ALREADY_MEMBER


class OnboardingAlreadyOpenException(VancedHTTPException):
    status_code = status.HTTP_409_CONFLICT
    detail = ErrorCode.ONBOARDING_ALREADY_OPEN


class OnboardingUnavailableException(VancedHTTPException):
    """The other side does not take it now; why is not told."""

    status_code = status.HTTP_409_CONFLICT
    detail = ErrorCode.ONBOARDING_UNAVAILABLE


class OnboardingClosedException(VancedHTTPException):
    status_code = status.HTTP_409_CONFLICT
    detail = ErrorCode.ONBOARDING_CLOSED


class OnboardingNotYourTurnException(VancedHTTPException):
    status_code = status.HTTP_409_CONFLICT
    detail = ErrorCode.ONBOARDING_NOT_YOUR_TURN


class OnboardingAlreadyReportedException(VancedHTTPException):
    status_code = status.HTTP_409_CONFLICT
    detail = ErrorCode.ONBOARDING_ALREADY_REPORTED


class OnboardingTooManyException(VancedHTTPException):
    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    detail = ErrorCode.TOO_MANY_REQUESTS


class OnboardingCooldownException(VancedHTTPException):
    """The collective card says until when."""

    status_code = status.HTTP_409_CONFLICT
    detail = ErrorCode.ONBOARDING_COOLDOWN


class NotPrincipalException(VancedHTTPException):
    status_code = status.HTTP_403_FORBIDDEN
    detail = ErrorCode.NOT_COLLECTIVE_PRINCIPAL


class NotVerifiedException(VancedHTTPException):
    status_code = status.HTTP_403_FORBIDDEN
    detail = ErrorCode.COLLECTIVE_NOT_VERIFIED


class ProfileUnavailableException(VancedHTTPException):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    detail = ErrorCode.PROFILE_SERVICE_UNAVAILABLE


class PersonRequiredException(VancedHTTPException):
    status_code = status.HTTP_403_FORBIDDEN
    detail = ErrorCode.ATTACHED_PERSON_REQUIRED


class TicketInvalidException(VancedHTTPException):
    status_code = status.HTTP_401_UNAUTHORIZED
    detail = ErrorCode.LIVE_TICKET_INVALID
