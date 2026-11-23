from fastapi import status

from core.schema.error import ErrorCode
from core.utils.exc.http import VancedHTTPException


class FieldNotFound(VancedHTTPException):
    status_code = status.HTTP_404_NOT_FOUND
    detail = ErrorCode.FIELD_NOT_FOUND


class FieldNotOptional(VancedHTTPException):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    detail = ErrorCode.FIELD_NOT_OPTIONAL
