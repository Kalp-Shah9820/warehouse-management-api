from itertools import count

from warehouse import services
from warehouse.models import Shuttle

numbers = count(1)


def create_shuttle():
    return Shuttle.objects.create(identifier="SHUTTLE-01", battery_percent=87)


def load_data(**changes):
    """Valid input for a load, with a new pallet number and barcode each time."""
    number = next(numbers)
    values = {
        "pallet_number": f"T-{number:05}",
        "barcode": f"T{number:05}",
        "product_name": "Test product",
        "quantity": 10,
        "location_code": "B2",
    }
    return {**values, **changes}


def load(user, location_code, **changes):
    return services.load_pallet(user, load_data(location_code=location_code, **changes))
