"""Read/query helpers for the customers context.

Both selectors rely on the tenant-aware default manager, so the returned
querysets are only re-evaluated (and thus filtered) at request time — call them
per request from ``get_queryset``.
"""

from typing import Optional

from django.db.models import QuerySet

from .models import Company, Customer


def list_companies() -> QuerySet:
    return Company.objects.alive().order_by("name")


def get_company(company_id) -> Optional[Company]:
    if not company_id:
        return None
    return Company.objects.alive().filter(pk=company_id).first()


def list_customers() -> QuerySet:
    return Customer.objects.alive().select_related("company").order_by("name")


def get_customer(customer_id) -> Optional[Customer]:
    if not customer_id:
        return None
    return Customer.objects.alive().filter(pk=customer_id).first()
