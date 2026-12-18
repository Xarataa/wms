"""The catalog screens' request and response shapes. Doc 04 §5.5."""

from rest_framework import serializers

from apps.catalog.models import BarcodeSource, Department


class BarcodeSerializer(serializers.Serializer):
    barcode = serializers.CharField()
    multiplier = serializers.IntegerField()  # BR-39: units per presentation
    isInternal = serializers.BooleanField()  # BR-69: WMS-<article>, printed here
    # `onec` for every code the WMS has asked 1C for (BR-37). The other values
    # are rows written while the WMS kept its own catalogue.
    source = serializers.ChoiceField(choices=BarcodeSource.choices)


class ArticleSerializer(serializers.Serializer):
    # BR-90: `key` identifies the product and is what every route takes;
    # `brand` and `article` are the two halves, sent apart because that is how
    # a screen shows them and how a person says them out loud. The article on
    # its own names a part number, not a product, so it is never an identifier
    # here — two rows may legitimately carry the same one.
    key = serializers.CharField()
    brand = serializers.CharField()
    article = serializers.CharField()
    itemName = serializers.CharField()
    unit = serializers.CharField()
    # An enum, not a bare CharField: the screen keys its Georgian labels off
    # these three values, and a loose `string` would let it key off the wrong
    # set entirely and still compile (doc 06 §4.5).
    department = serializers.ChoiceField(choices=Department.choices)
    departmentReviewed = serializers.BooleanField()  # BR-36
    # BR-89: the number this product is known by now, or null. Shown on the row
    # so an article nobody orders any more explains itself rather than looking
    # like a product with a missing barcode.
    replacedBy = serializers.CharField(allow_null=True)
    hasBarcodes = serializers.BooleanField()  # BR-61
    barcodes = BarcodeSerializer(many=True)
    isDiscontinued = serializers.BooleanField()
    unitPrice = serializers.CharField(allow_null=True)


class RenumberSerializer(serializers.Serializer):
    """BR-89. Null clears the link."""

    replacedBy = serializers.CharField(required=False, allow_null=True, allow_blank=True)


class ArticleListSerializer(serializers.Serializer):
    articles = ArticleSerializer(many=True)
    # How many matched, before the page limit. Without it a manager searching a
    # catalogue of several thousand reads a truncated list as the whole answer.
    total = serializers.IntegerField()


class ArticleDepartmentSerializer(serializers.Serializer):
    key = serializers.CharField()
    brand = serializers.CharField()
    article = serializers.CharField()
    department = serializers.ChoiceField(choices=Department.choices)
    departmentReviewed = serializers.BooleanField()


class DepartmentSerializer(serializers.Serializer):
    department = serializers.ChoiceField(choices=Department.choices)
