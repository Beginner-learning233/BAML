"""Static diagnostics only. No process creation or runtime capability inference."""
from dataclasses import dataclass
from pathlib import Path
import os

from ..config.privacy import sensitive
from .command import arguments, executable, LaunchError
from ..storage.path_guard import check_client, check_game
from ..storage.workspace import external_root, inspect_tree


@dataclass(frozen=True)
class Check:
    subject: str
    level: str
    detail: str
    values: tuple = ()


def client_checks(manager):
    cfg = manager.current
    path = Path(cfg.client)
    rows = []
    if cfg.game_dir:
        try:
            check_game(manager.file.root, cfg.game_dir)
            rows.append(Check("gameDir", "pass", "gameValid"))
        except (ValueError, OSError):
            rows.append(Check("gameDir", "block", "gameInvalid"))
    try:
        arguments(path, cfg.arguments)
        if sensitive(cfg.arguments):
            rows.append(Check("args", "block", "privateArgs"))
        else:
            rows.append(Check("args", "pass", "syntaxOk"))
    except (LaunchError, UnicodeError, ValueError):
        rows.append(Check("args", "block", "badArgs"))
    if not cfg.client:
        return [Check("client", "block", "noClient")] + rows
    try:
        check_client(manager.file.root, cfg.client, False)
    except (OSError, ValueError):
        return [Check("client", "block", "badClient")] + rows
    rows.append(Check("pathSafety", "pass", "safePath"))
    try:
        with os.scandir(path.parent) as entries:
            next(entries, None)
        rows.append(Check("parentFolder", "pass", "readable"))
    except OSError:
        rows.append(Check("parentFolder", "block", "permissionHelp"))
    try:
        executable(manager)
        with path.open("rb") as stream:
            stream.read(1)
        rows.append(Check("client", "pass", "exeOk"))
    except LaunchError as exc:
        rows.append(Check("client", "block", str(exc)))
    except OSError:
        rows.append(Check("client", "block", "permissionHelp"))
    return rows


def workspace_check(manager, progress=lambda n: None, inventory=None):
    if not manager.current.external:
        return Check("external", "warn", "optionalExternal")
    try:
        folder = external_root(manager.file.root, manager.current)
        inventory = inventory or inspect_tree(folder, progress)
        return Check("external", "pass" if inventory.files else "warn",
                     "externalStats" if inventory.files else "emptyExternal",
                     (inventory.folders, inventory.files, inventory.size))
    except FileNotFoundError:
        return Check("external", "block", "missingExternal")
    except ValueError:
        return Check("external", "block", "unsafeExternal")
    except OSError:
        return Check("external", "block", "permissionHelp")


def snapshot_checks(snapshot):
    analysis = snapshot.analysis
    issues = len(snapshot.warnings)
    return [
        Check("repo", "warn" if issues else "pass", "repoStats" if issues else "repoClear",
              (len(snapshot.records), len(snapshot.enabled), issues)),
        Check("presets", "block" if snapshot.damaged else "pass",
              "damaged" if snapshot.damaged else "presetReady"),
        Check("conflict", "warn" if analysis.collisions else "pass",
              "conflictHelp" if analysis.collisions else "staticClear", (len(analysis.collisions),)),
        Check("depIssue", "warn" if analysis.problems or snapshot.rule_errors else "pass",
              "rulesHelp" if snapshot.rule_errors else ("depHelpCheck" if analysis.problems else "staticClear"),
              (len(analysis.problems),))
    ]


def diagnose(presets, progress=lambda n: None, inventory=None):
    vault = presets.repo.vault
    rows = client_checks(vault.manager)
    rows.append(workspace_check(vault.manager, progress, inventory))
    try:
        with vault.lock(readonly=True):
            snapshot = presets.run_locked()
            checks = snapshot_checks(snapshot)
        rows.extend(checks)
    except (OSError, ValueError):
        rows.append(Check("repo", "block", "staleLaunch"))
    rows.append(Check("runtime", "warn", "runtimeUnknown"))
    return rows
