from __future__ import annotations

from frontend_analyzer.models import AffectedCodePackage, RuntimeApiEvent, SchemaChange


DEFAULT_LLM_CONSTRAINTS = [
    "Modify only code required by the detected API schema change.",
    "Do not modify backend code or unrelated frontend files.",
    "Preserve existing UI structure and behavior unless the schema change requires a safe adaptation.",
    "Preserve loading, success, empty, and error states.",
    "Handle null, undefined, and missing values safely.",
    "Do not invent backend fields that are absent from the new schema.",
    "Return a focused patch suitable for application in a temporary working copy.",
]


def make_package(
    *,
    run_id: str,
    event: RuntimeApiEvent,
    old_schema: dict,
    new_schema: dict,
    changes: list[SchemaChange],
    evidence,
    snippets,
) -> AffectedCodePackage:
    return AffectedCodePackage(
        run_id=run_id,
        endpoint=event.endpoint,
        method=event.method,
        page_url=event.page_url,
        route=event.route,
        old_schema=old_schema,
        new_schema=new_schema,
        changes=changes,
        evidence=evidence,
        snippets=snippets,
        constraints=DEFAULT_LLM_CONSTRAINTS,
    )
