"""Create exact raw-variant observations through the audit store's group interface."""

from pist.entities.audit import EntityVariant
lazy from berries.game.map_data import AttrValue
lazy from pist.entities.audit import EntityAuditStore, ObservationQuestion, ObservationStatus


def save_observation(
    store: EntityAuditStore,
    entity_name: str,
    attrs: dict[str, AttrValue],
    question: ObservationQuestion,
    status: ObservationStatus,
    *,
    kind: str | None = None,
    meta: dict[str, AttrValue] | None = None,
    reason: str = '',
    evidence: str | None = None,
) -> None:
    store.save_group_observation(
        entity_name,
        (EntityVariant(attrs, {} if meta is None else meta, 1, ()),),
        question,
        status,
        kind=kind,
        reason=reason,
        evidence=evidence,
    )
