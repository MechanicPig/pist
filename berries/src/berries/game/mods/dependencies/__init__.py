"""Dependency queries, loading, diagnostics and impact analysis."""

from .conflicts import ModConflictRule
from .diagnostics import (
    BlockedDep,
    CyclicDep,
    DepChain,
    DepIssue,
    DirectDepIssue,
    DisabledDep,
    DuplicateName,
    IncompatibleDep,
    MissingDep,
    ModIssue,
    diagnose,
)
from .graph import DepDecl, DepGraph
from .impact import DepImpact, removal_impact
from .loading import (
    LoadingStrategy,
    ModLoading,
    ModLoadingIssue,
    UnsatisfiedDep,
    load_everest,
    loading_strategy_context,
    resolve_mod_loading,
)
from .requirements import BuiltinVersions, Dependency, is_mod_dependency, iter_deps

__all__ = [
    'BlockedDep',
    'BuiltinVersions',
    'CyclicDep',
    'DepChain',
    'DepDecl',
    'DepGraph',
    'DepImpact',
    'DepIssue',
    'Dependency',
    'DirectDepIssue',
    'DisabledDep',
    'DuplicateName',
    'IncompatibleDep',
    'LoadingStrategy',
    'MissingDep',
    'ModConflictRule',
    'ModIssue',
    'ModLoading',
    'ModLoadingIssue',
    'UnsatisfiedDep',
    'diagnose',
    'is_mod_dependency',
    'iter_deps',
    'load_everest',
    'loading_strategy_context',
    'removal_impact',
    'resolve_mod_loading',
]
