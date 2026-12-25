"""Present the activation state and requirements of individual manifest entries."""

from berries.game.mods.dependencies import DuplicateName
from berries.game.mods.manifest import DEFAULT_VERSION
lazy from berries.cli.output import Record
lazy from berries.game.mods.inventory import ModInfo, Provider
lazy from berries.game.mods.management import DepStatus, ModView


def mod(info: ModInfo, *, enabled: bool) -> Record:
    return {
        'file': info.filename,
        'enabled': enabled,
        'modules': [
            {'name': entry.name, 'version': (entry.version or DEFAULT_VERSION).text}
            for entry in info.manifest
        ],
    }


def provider(entry: Provider) -> Record:
    return {
        'file': entry.filename,
        'index': entry.index,
        'name': entry.name,
        'version': (entry.metadata.version or DEFAULT_VERSION).text,
    }


def module(view: ModView, entry: Provider) -> Record:
    state = view[entry]
    return {**provider(entry), 'enabled': state.enabled, 'loaded': state.loaded}


def requirement(status: DepStatus) -> Record:
    current = status.current_version
    return {
        'name': status.name,
        'declared': status.spec.name,
        'required': (status.spec.version or DEFAULT_VERSION).text,
        'optional': status.optional,
        'state': status.state,
        'current': current.text if current is not None else None,
        'selected': status.selected.filename if status.selected is not None else None,
        'candidates': [p.filename for p in status.providers],
        'compatible': [p.filename for p in status.compatible],
    }


def details(view: ModView, provider: Provider, *, include_optional: bool) -> Record:
    issues = view[provider].issues
    return {
        **module(view, provider),
        'dependencies': [
            requirement(dep)
            for dep in view.dependencies(provider)
            if include_optional or not dep.optional
        ],
        'issues': [issue.kind for issue in issues],
        'causes': [
            {
                'file': cause.filename,
                'name': cause.name,
                'requires': cause.spec.name,
                'kind': cause.kind,
            }
            for issue in issues
            if not isinstance(issue, DuplicateName)
            for cause in view.iter_root_causes(issue)
        ],
    }
