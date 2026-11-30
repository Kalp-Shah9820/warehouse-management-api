"""Stock errors.

default_code becomes the "code" in the response, and fields tells the UI which input to mark
(see config/exceptions.py).
"""
from rest_framework import status
from rest_framework.exceptions import APIException


class StockError(APIException):
    status_code = status.HTTP_409_CONFLICT
    field = "location_code"

    @property
    def fields(self):
        return {self.field: [str(self.detail)]}


class TransferPoint(StockError):
    status_code = status.HTTP_400_BAD_REQUEST
    default_code = "transfer_point"
    default_detail = "A1 is the transfer point and cannot store a pallet."


class LocationOccupied(StockError):
    default_code = "location_occupied"
    default_detail = "This location already holds a pallet."


class LocationEmpty(StockError):
    default_code = "location_empty"
    default_detail = "There is no pallet at this location."


class PalletMismatch(StockError):
    default_code = "pallet_mismatch"
    default_detail = "This location now holds a different pallet."
    field = "pallet_number"


class DuplicatePallet(StockError):
    default_code = "duplicate_pallet"
    default_detail = "A pallet with this number is already in stock."
    field = "pallet_number"


class DuplicateBarcode(StockError):
    default_code = "duplicate_barcode"
    default_detail = "A pallet with this barcode is already in stock."
    field = "barcode"
