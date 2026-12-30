from rest_framework import status
from rest_framework.exceptions import APIException


class SoldOut(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "Not enough tickets left in this tier."
    default_code = "sold_out"


class BookingClosed(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "This event is not open for booking."
    default_code = "booking_closed"


class IdempotencyKeyReuse(APIException):
    status_code = status.HTTP_422_UNPROCESSABLE_ENTITY
    default_detail = "This Idempotency-Key was already used with a different request."
    default_code = "idempotency_key_reuse"
