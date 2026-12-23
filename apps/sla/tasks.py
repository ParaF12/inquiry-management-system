"""Celery tasks for the SLA engine.

The clock is **not** an in-memory timer: deadlines live in PostgreSQL and a
periodic sweep re-evaluates them. Every task is idempotent — re-running it, or
running two overlapping workers, cannot emit a duplicate warning/breach or a
second escalation event (see ``services`` and the model-level constraints).

Because workers run outside a request, each task binds the instance's tenant
into the context (so managers/enums behave consistently) and clears it again.
"""

import logging

from celery import shared_task

from apps.tenants.context import clear_current_tenant, set_current_tenant

from . import services
from .models import SLAInstance, SLAInstanceStatus

logger = logging.getLogger(__name__)


@shared_task(name="sla.evaluate_sla_instance")
def evaluate_sla_instance(instance_id) -> dict:
    """Evaluate a single SLA clock (warning / breach detection)."""
    instance = (
        SLAInstance.all_objects.alive()
        .filter(pk=instance_id)
        .select_related("inquiry", "policy", "tenant")
        .first()
    )
    if instance is None:
        return {"instance": str(instance_id), "skipped": True}

    token = set_current_tenant(instance.tenant)
    try:
        result = services.evaluate_instance(instance)
    finally:
        clear_current_tenant(token)
    return {"instance": str(instance_id), **result}


@shared_task(name="sla.sweep_sla_deadlines")
def sweep_sla_deadlines(tenant_id=None) -> dict:
    """Sweep every running clock and act on warnings/breaches.

    Paused and final instances are skipped (their clock is stopped / settled),
    so this never breaches a paused inquiry.
    """
    queryset = (
        SLAInstance.all_objects.alive()
        .filter(status=SLAInstanceStatus.ACTIVE)
        .select_related("inquiry", "policy", "tenant")
    )
    if tenant_id is not None:
        queryset = queryset.filter(tenant_id=tenant_id)

    evaluated = warned = breached = skipped = 0
    for instance in queryset.iterator():
        token = set_current_tenant(instance.tenant)
        try:
            result = services.evaluate_instance(instance)
        finally:
            clear_current_tenant(token)
        if result["skipped"]:
            skipped += 1
            continue
        evaluated += 1
        warned += int(result["warning"])
        breached += int(
            result["first_response_breach"] or result["resolution_breach"]
        )

    summary = {
        "evaluated": evaluated,
        "warned": warned,
        "breached": breached,
        "skipped": skipped,
    }
    logger.info("SLA sweep complete: %s", summary)
    return summary
