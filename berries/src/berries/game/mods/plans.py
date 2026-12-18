"""Immutable results of checking, switching and previewing changes to Mod packages."""

from dataclasses import dataclass
from functools import cached_property

from .dependencies import DepImpact
from .diagnostics import ModIssue
from .loading import ModLoading
from .resolution import ResolutionIssue


@dataclass(frozen=True)
class ModChanges:
    """Only switches of already installed packages, excluding additions and removals."""

    to_enable: tuple[str, ...]
    to_disable: tuple[str, ...]


@dataclass(frozen=True)
class ModSelection:
    """Complete file lists for one inventory, in discovery order."""

    enabled: tuple[str, ...]
    disabled: tuple[str, ...]

    @cached_property
    def enabled_set(self) -> frozenset[str]:
        return frozenset(self.enabled)

    @cached_property
    def disabled_set(self) -> frozenset[str]:
        return frozenset(self.disabled)

    def changes_from(self, previous: ModSelection) -> ModChanges:
        enabled, disabled = previous.enabled_set, previous.disabled_set
        return ModChanges(
            to_enable=tuple(f for f in self.enabled if f in disabled),
            to_disable=tuple(f for f in self.disabled if f in enabled),
        )


@dataclass(frozen=True)
class ModCheck:
    """One selection, its actual static load order and inventory-aware diagnoses."""

    selection: ModSelection
    loading: ModLoading
    issues: tuple[ModIssue, ...]


@dataclass(frozen=True)
class _CheckedSelection:
    check: ModCheck

    @property
    def selection(self) -> ModSelection:
        return self.check.selection

    @property
    def issues(self) -> tuple[ModIssue, ...]:
        return self.check.issues


@dataclass(frozen=True)
class _SwitchPlan(_CheckedSelection):
    """Proposed selection and switches relative to the original installation."""

    changes: ModChanges

    def can_apply(self, *, allow_issues: bool = False) -> bool:
        """Whether this plan passes static checks, independent of on-disk changes."""
        return allow_issues or not self.issues


@dataclass(frozen=True)
class ModPlan(_SwitchPlan):
    """A diagnostic selection cannot be applied when resolution failed."""

    resolution_issues: tuple[ResolutionIssue, ...] = ()

    def can_apply(self, *, allow_issues: bool = False) -> bool:
        return not self.resolution_issues and super().can_apply(allow_issues=allow_issues)


@dataclass(frozen=True)
class ModEnablePlan(ModPlan):
    """An incremental activation plan that preserves every currently enabled package."""


@dataclass(frozen=True)
class ModDisablePlan(_SwitchPlan):
    """A switch plan with impact assessed among enabled packages only."""

    impact: DepImpact


@dataclass(frozen=True)
class ModAddition:
    """New physical packages and the activation plan for the expanded inventory."""

    added: tuple[str, ...]
    plan: ModEnablePlan


@dataclass(frozen=True)
class ModRemoval(_CheckedSelection):
    """Proposed physical removal, its installation-wide impact and remaining selection."""

    removed: tuple[str, ...]
    impact: DepImpact
