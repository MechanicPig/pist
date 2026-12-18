"""Local Mod packages, Everest loading and dependency-aware selection."""

from .constraints import DuplicateProviders, ModConflict, ModRequirement, ResolutionCycle
from .dependencies import DepImpact
from .diagnostics import (
    BlockedDep,
    CyclicDep,
    DepIssue,
    DisabledDep,
    DuplicateName,
    IncompatibleDep,
    MissingDep,
    ModIssue,
)
from .graph import DepDeclaration, DepGraph
from .inspection import DepState, DepStatus, ModScope, ModuleState, ModView
from .inventory import InstalledMod, ModInventory, Provider
from .loading import ModLoading, ModLoadingIssue, resolve_mod_loading
from .local import (
    COLLAB_ID_FILENAME,
    IGNORED_DEPENDENCY_NAMES,
    MANIFEST_FALLBACK_FILENAME,
    MANIFEST_FILENAME,
    MANIFEST_FILENAMES,
    MODS_DIRNAME,
    CollabIDIssue,
    LocalMod,
    find_collab_id,
    find_manifest,
    is_mod_dependency,
    parse_collab_id,
    parse_manifest,
)
from .management import ModManager
from .plans import (
    ModAddition,
    ModChanges,
    ModCheck,
    ModDisablePlan,
    ModEnablePlan,
    ModPlan,
    ModRemoval,
    ModSelection,
)
from .requirements import DependencyIssue
from .resolution import ResolutionConflict, ResolutionIssue, ResolutionLimit

__all__ = [
    'COLLAB_ID_FILENAME',
    'IGNORED_DEPENDENCY_NAMES',
    'MANIFEST_FALLBACK_FILENAME',
    'MANIFEST_FILENAME',
    'MANIFEST_FILENAMES',
    'MODS_DIRNAME',
    'BlockedDep',
    'CollabIDIssue',
    'CyclicDep',
    'DepDeclaration',
    'DepGraph',
    'DepImpact',
    'DepIssue',
    'DepState',
    'DepStatus',
    'DependencyIssue',
    'DisabledDep',
    'DuplicateName',
    'DuplicateProviders',
    'IncompatibleDep',
    'InstalledMod',
    'LocalMod',
    'MissingDep',
    'ModAddition',
    'ModChanges',
    'ModCheck',
    'ModConflict',
    'ModDisablePlan',
    'ModEnablePlan',
    'ModInventory',
    'ModIssue',
    'ModLoading',
    'ModLoadingIssue',
    'ModManager',
    'ModPlan',
    'ModRemoval',
    'ModRequirement',
    'ModScope',
    'ModSelection',
    'ModView',
    'ModuleState',
    'Provider',
    'ResolutionConflict',
    'ResolutionCycle',
    'ResolutionIssue',
    'ResolutionLimit',
    'find_collab_id',
    'find_manifest',
    'is_mod_dependency',
    'parse_collab_id',
    'parse_manifest',
    'resolve_mod_loading',
]
