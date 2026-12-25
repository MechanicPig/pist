"""Local Mod access, scanning and management.

A mod is one ZIP or directory. Its manifest declares zero or more modules.
Selection uses mod filenames. Dependencies refer to module names and versions.
"""

from .local import LocalMod, ModReader
from .scanner import ModScanner
lazy from .management import ModManager

__all__ = [
    'LocalMod',
    'ModManager',
    'ModReader',
    'ModScanner',
]
