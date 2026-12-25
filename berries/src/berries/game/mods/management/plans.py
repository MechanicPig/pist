"""Immutable results of checking, switching and previewing changes to mods."""

from dataclasses import dataclass, field
from functools import cached_property

from berries.game.mods.dependencies import diagnose
lazy from berries.game.mods.dependencies import (
    BuiltinVersions,
    DepGraph,
    DepImpact,
    ModIssue,
    ModLoading,
)
lazy from berries.game.mods.resolution import ResolutionIssue
lazy from berries.game.mods.selection import ModChanges, ModSelection

from .inspection import ModView


@dataclass(frozen=True)
class ModCheck:
    """One selection, its actual static load order and inventory-aware diagnoses."""

    selection: ModSelection
    loading: ModLoading
    graph: DepGraph = field(kw_only=True, repr=False)
    builtin_versions: BuiltinVersions = field(kw_only=True)

    @cached_property
    def issues(self) -> tuple[ModIssue, ...]:
        return tuple(
            diagnose(
                self.loading, self.graph.by_name, self.selection.enabled_set, self.builtin_versions
            )
        )

    def inspect(self) -> ModView:
        """Query this result's inventory without repeating the load simulation."""
        return ModView(self)


@dataclass(frozen=True)
class ModPlan(ModCheck):
    """A checked target inventory and switches of files common to both inventories."""

    changes: ModChanges

    def can_apply(self, *, allow_issues: bool = False) -> bool:
        """Check static eligibility only. No file operations are performed or validated."""
        return allow_issues or not self.issues


@dataclass(frozen=True, kw_only=True)
class ModResolvePlan(ModPlan):
    """A target selection whose unsolved requirements always prevent application."""

    resolution_issues: tuple[ResolutionIssue, ...] = ()

    def can_apply(self, *, allow_issues: bool = False) -> bool:
        return not self.resolution_issues and super().can_apply(allow_issues=allow_issues)


@dataclass(frozen=True)
class ModEnablePlan(ModResolvePlan):
    """An incremental activation that preserves every currently enabled mod."""


@dataclass(frozen=True)
class ModDisablePlan(ModPlan):
    """A reduction of the enabled set with impact in the operation's scope."""

    impact: DepImpact


@dataclass(frozen=True)
class ModAddition(ModEnablePlan):
    """Activation in the expanded inventory. Newly added files are separate from switches."""

    added: tuple[str, ...]


@dataclass(frozen=True)
class ModRemoval(ModDisablePlan):
    """Physical removal checks the remaining inventory and considers disabled consumers too."""

    removed: tuple[str, ...]
