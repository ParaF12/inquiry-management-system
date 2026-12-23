"""Reusable DRF pagination classes."""

from rest_framework.pagination import CursorPagination, PageNumberPagination


class StandardResultsSetPagination(PageNumberPagination):
    """Page-number pagination for admin-style, jump-to-page lists."""

    page_size = 25
    page_size_query_param = "page_size"
    max_page_size = 100


class DefaultCursorPagination(CursorPagination):
    """Opaque, stable cursor pagination for large, frequently-changing lists."""

    page_size = 25
    page_size_query_param = "page_size"
    max_page_size = 100
    ordering = "-created_at"
