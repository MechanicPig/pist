"""Resolve manual review coverage after classification-irrelevant attributes are removed."""

from collections import defaultdict
from dataclasses import dataclass
from types import MappingProxyType
lazy from collections.abc import Iterable, Mapping

from .models import ObservationQuestion, ObservationStatus
lazy from .models import EntityVariantSignature, VariantObservation


@dataclass(frozen=True, slots=True)
class VariantReviewIndex:
    """Classification evidence shared by equivalent raw variants, without modifying storage."""

    observations: Mapping[EntityVariantSignature, tuple[VariantObservation, ...]]

    @classmethod
    def build(
        cls, records: Iterable[tuple[EntityVariantSignature, VariantObservation]]
    ) -> VariantReviewIndex:
        grouped: dict[EntityVariantSignature, list[VariantObservation]] = defaultdict(list)
        for signature, observation in records:
            if observation.status is ObservationStatus.CONFLICT or (
                observation.question is ObservationQuestion.ENTITY_CLASSIFICATION
                and observation.status
                in {ObservationStatus.CONFIRMED, ObservationStatus.NOT_COLLECTIBLE}
            ):
                grouped[signature].append(observation)
        return cls(MappingProxyType({key: tuple(values) for key, values in grouped.items()}))

    def needs_review(self, signature: EntityVariantSignature) -> bool:
        """Require review for new or conflicting combinations, not equivalent confirmed variants."""
        return self.outcome(signature) is True

    def outcome(self, signature: EntityVariantSignature) -> VariantObservation | bool:
        """Return the agreed observation, or whether the variant still needs review."""
        if not self.observations:
            return False
        evidence = self.observations.get(signature, ())
        if not evidence:
            return True
        first = evidence[0]
        if first.status is ObservationStatus.CONFLICT or any(
            (item.status, item.kind) != (first.status, first.kind) for item in evidence
        ):
            return True
        return first
