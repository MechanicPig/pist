"""Enabled and disabled files and the changes between two selections."""

from dataclasses import dataclass
from functools import cached_property


@dataclass(frozen=True)
class ModChanges:
    """Only switches of already installed mods, excluding additions and removals."""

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
