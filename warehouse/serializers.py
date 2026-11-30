from django.core.validators import RegexValidator
from rest_framework import serializers

from warehouse.models import Location, Pallet, Shuttle, StockMovement

# --- Input --------------------------------------------------------------------


class UpperCaseField(serializers.CharField):
    """Trims (as every CharField does) and converts to upper case before validation."""

    def to_internal_value(self, data):
        value = super().to_internal_value(data)
        # Only ASCII: "ß".upper() is "SS", which would turn invalid input into valid input.
        return value.upper() if value.isascii() else value


check_pallet_number = RegexValidator(
    r"^[A-Z0-9-]{3,32}\Z", "Use 3 to 32 letters, digits or hyphens."
)


class LoadSerializer(serializers.Serializer):
    pallet_number = UpperCaseField(validators=[check_pallet_number])
    barcode = UpperCaseField(
        validators=[RegexValidator(r"^[A-Z0-9]{4,64}\Z", "Use 4 to 64 letters or digits.")]
    )
    product_name = serializers.CharField(max_length=120)
    quantity = serializers.IntegerField(min_value=1, max_value=100000)
    location_code = UpperCaseField()


class UnloadSerializer(serializers.Serializer):
    location_code = UpperCaseField()
    # Optional: the pallet expected there. An empty value is an error, not "no check".
    pallet_number = UpperCaseField(required=False, validators=[check_pallet_number])


class PalletQuerySerializer(serializers.Serializer):
    status = serializers.ChoiceField(
        choices=Pallet.Status.choices, required=False, allow_blank=True
    )
    search = serializers.CharField(max_length=120, required=False, allow_blank=True)


class MovementQuerySerializer(serializers.Serializer):
    limit = serializers.IntegerField(min_value=1, max_value=200, default=50)


# --- Output -------------------------------------------------------------------


class PalletSerializer(serializers.ModelSerializer):
    location = serializers.CharField(source="location.code", default=None)
    loaded_by = serializers.CharField(source="loaded_by.username")
    unloaded_by = serializers.CharField(source="unloaded_by.username", default=None)

    class Meta:
        model = Pallet
        fields = [
            "id",
            "pallet_number",
            "barcode",
            "product_name",
            "quantity",
            "status",
            "location",
            "loaded_at",
            "loaded_by",
            "unloaded_at",
            "unloaded_by",
        ]
        read_only_fields = fields


class LocationSerializer(serializers.ModelSerializer):
    pallet = serializers.SerializerMethodField()

    class Meta:
        model = Location
        fields = ["code", "column", "row", "kind", "pallet"]
        read_only_fields = fields

    def get_pallet(self, location):
        # A location has at most one pallet: the database does not allow a second one.
        pallets = list(location.pallets.all())
        return PalletSerializer(pallets[0]).data if pallets else None


class MovementSerializer(serializers.ModelSerializer):
    pallet_number = serializers.CharField(source="pallet.pallet_number")
    product_name = serializers.CharField(source="pallet.product_name")
    quantity = serializers.IntegerField(source="pallet.quantity")
    from_location = serializers.CharField(source="from_location.code")
    to_location = serializers.CharField(source="to_location.code")
    performed_by = serializers.CharField(source="performed_by.username")

    class Meta:
        model = StockMovement
        fields = [
            "id",
            "type",
            "pallet_number",
            "product_name",
            "quantity",
            "from_location",
            "to_location",
            "performed_by",
            "created_at",
        ]
        read_only_fields = fields


class ShuttleSerializer(serializers.ModelSerializer):
    class Meta:
        model = Shuttle
        fields = ["identifier", "status", "battery_percent", "last_operation_at", "updated_at"]
        read_only_fields = fields
