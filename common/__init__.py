"""Shared, cross-cutting building blocks for the modular monolith.

Contains framework-level utilities reused by every bounded-context app
(base models, API exception handling, pagination, permissions, health checks).
It must not contain business logic.
"""
