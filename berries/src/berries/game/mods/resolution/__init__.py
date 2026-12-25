"""Constraint sources and results of dependency resolution."""

from .constraints import DuplicateProviders, ModRequirement, ResolutionCycle
from .solver import ResolutionConflict, ResolutionIssue, ResolutionLimit

__all__ = [
    'DuplicateProviders',
    'ModRequirement',
    'ResolutionConflict',
    'ResolutionCycle',
    'ResolutionIssue',
    'ResolutionLimit',
]
