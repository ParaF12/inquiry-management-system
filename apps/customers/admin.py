"""Admin configuration for the customers context."""

from django.contrib import admin

from .models import Company, Customer


@admin.register(Company)
class CompanyAdmin(admin.ModelAdmin):
    list_display = ("name", "domain", "tenant")
    search_fields = ("name", "domain")
    readonly_fields = ("id", "created_at", "updated_at", "tenant")


@admin.register(Customer)
class CustomerAdmin(admin.ModelAdmin):
    list_display = ("name", "email", "type", "company", "tenant", "is_active")
    list_filter = ("type", "is_active")
    search_fields = ("name", "email", "phone")
    readonly_fields = ("id", "created_at", "updated_at", "tenant")
