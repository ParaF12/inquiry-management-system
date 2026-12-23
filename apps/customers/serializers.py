"""Serializers for the customers context."""

from rest_framework import serializers

from .models import Company, Customer


class CompanySerializer(serializers.ModelSerializer):
    """Tenant-scoped company representation."""

    class Meta:
        model = Company
        fields = (
            "id",
            "name",
            "domain",
            "address",
            "custom_fields",
            "created_at",
        )
        read_only_fields = ("id", "created_at")


class CustomerSerializer(serializers.ModelSerializer):
    """Tenant-scoped customer representation."""

    company = serializers.PrimaryKeyRelatedField(
        queryset=Company.all_objects.alive(),
        required=False,
        allow_null=True,
    )

    class Meta:
        model = Customer
        fields = (
            "id",
            "name",
            "email",
            "phone",
            "type",
            "company",
            "locale",
            "timezone",
            "custom_fields",
            "is_active",
            "created_at",
        )
        read_only_fields = ("id", "created_at")

    def validate_company(self, value):
        # A customer's company must belong to the same (current) tenant.
        if value is None:
            return value
        tenant = self.context["request"].tenant
        if tenant is None or value.tenant_id != tenant.id:
            raise serializers.ValidationError(
                "Company must belong to your tenant."
            )
        return value
