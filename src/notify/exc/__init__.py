from fastapi import status

from core.schema.error import ErrorCode
from core.utils.exc.http import VancedHTTPException


class ClientNotExistsException(VancedHTTPException):
    status_code = status.HTTP_404_NOT_FOUND
    detail = ErrorCode.NOTIFY_CLIENT_NOT_FOUND


class TransportNotSupportedException(VancedHTTPException):
    status_code = status.HTTP_400_BAD_REQUEST
    detail = ErrorCode.NOTIFY_TRANSPORT_NOT_SUPPORTED


class WebPushClientInvalidException(VancedHTTPException):
    status_code = status.HTTP_400_BAD_REQUEST
    detail = ErrorCode.WEBPUSH_CLIENT_INVALID


class WebPushNotConfiguredException(VancedHTTPException):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    detail = ErrorCode.WEBPUSH_NOT_CONFIGURED


class TelegramClientInvalidException(VancedHTTPException):
    status_code = status.HTTP_400_BAD_REQUEST
    detail = ErrorCode.TELEGRAM_CLIENT_INVALID


class NotificationTypeUnknownException(VancedHTTPException):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    detail = ErrorCode.NOTIFY_TYPE_UNKNOWN


class NotificationTypeWithoutChannelException(VancedHTTPException):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    detail = ErrorCode.NOTIFY_TYPE_WITHOUT_CHANNEL


class NotificationTypeWithoutConnectedChannelException(VancedHTTPException):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    detail = ErrorCode.NOTIFY_TYPE_WITHOUT_CONNECTED_CHANNEL
