#!/usr/bin/env python3
"""Merge first-use conversation data without overwriting either account's files."""
import argparse
import filecmp
import fcntl
import os
from pathlib import Path
import shutil
import sys
import tempfile

DIRECTORIES = ('projects', 'sessions', 'tasks', 'file-history', 'session-env', 'shell-snapshots', 'downloads')


def contained(path, root):
    try:
        return path.resolve().is_relative_to(root.resolve())
    except (OSError, RuntimeError):
        return False


def exists(path):
    return path.exists() or path.is_symlink()


def check_shared(root):
    for directory, dirs, files in os.walk(root, followlinks=False):
        for name in dirs + files:
            path = Path(directory) / name
            if path.is_symlink() and not contained(path, root):
                raise ValueError('shared conversation symlink escapes shared root')


def inventory(src, dst, shared, actions):
    if src.is_symlink():
        value = os.readlink(src)
        if not contained(dst.parent / value, shared):
            raise ValueError('conversation symlink would escape after migration')
        if exists(dst):
            if not dst.is_symlink() or os.readlink(dst) != value:
                raise ValueError('conflicting conversation symlinks; both copies preserved')
        else:
            actions.append(('link', src, dst))
    elif src.is_dir():
        if exists(dst) and (dst.is_symlink() or not dst.is_dir()):
            raise ValueError('conflicting conversation directory; both copies preserved')
        actions.append(('directory', src, dst))
        for child in sorted(src.iterdir()):
            inventory(child, dst / child.name, shared, actions)
    elif src.is_file():
        if exists(dst):
            if dst.is_symlink() or not dst.is_file() or not filecmp.cmp(src, dst, shallow=False):
                raise ValueError('conflicting conversation file; both copies preserved')
        else:
            actions.append(('file', src, dst))
    else:
        raise ValueError('unsupported conversation file type')


def merge(profile, shared):
    profile = profile.resolve()
    shared = shared.resolve()
    check_shared(shared)
    plans, actions = [], []
    for name in (*DIRECTORIES, 'history.jsonl'):
        src, dst = profile / '.claude' / name, shared / name
        if dst.is_symlink():
            raise ValueError('shared conversation entry must not be a symlink')
        if src.is_symlink():
            if src.resolve() != dst:
                raise ValueError('profile conversation link points to the wrong shared entry')
            continue
        if name in DIRECTORIES:
            if exists(dst) and not dst.is_dir():
                raise ValueError('shared conversation directory has the wrong type')
            if exists(src):
                if not src.is_dir():
                    raise ValueError('profile conversation directory has the wrong type')
                inventory(src, dst, shared, actions)
        else:
            if any(exists(p) and not p.is_file() for p in (src, dst)):
                raise ValueError('conversation history must be a regular file')
        plans.append((name, src, dst))

    # All directories and history are checked before any migration writes.
    for kind, src, dst in actions:
        if kind == 'directory':
            dst.mkdir(mode=0o700, exist_ok=True)
        elif kind == 'link':
            dst.symlink_to(os.readlink(src))
        else:
            fd, name = tempfile.mkstemp(prefix='.merge-', dir=dst.parent)
            temporary = Path(name)
            try:
                with os.fdopen(fd, 'wb') as output, src.open('rb') as source:
                    shutil.copyfileobj(source, output)
                    output.flush()
                    os.fsync(output.fileno())
                # Exclusive publication: another writer cannot be overwritten.
                try:
                    os.link(temporary, dst)
                except FileExistsError:
                    if dst.is_symlink() or not dst.is_file() or not filecmp.cmp(src, dst, shallow=False):
                        raise ValueError('conversation destination changed; originals preserved') from None
            finally:
                temporary.unlink(missing_ok=True)

    history_snapshots = {}
    for name, src, dst in plans:
        if name in DIRECTORIES:
            dst.mkdir(mode=0o700, exist_ok=True)
        else:
            existing = dst.read_bytes() if dst.exists() else b''
            known = set(existing.splitlines())
            pending = []
            if src.exists():
                history_snapshots[src] = src.read_bytes()
                for line in history_snapshots[src].splitlines():
                    if line not in known:
                        pending.append(line + b'\n')
                        known.add(line)
            with dst.open('ab') as target:
                if pending and existing and not existing.endswith(b'\n'):
                    target.write(b'\n')
                target.writelines(pending)
                target.flush()
                os.fsync(target.fileno())
            dst.chmod(0o600)
    # Recheck all source data before removing any legacy entry. A cooperating
    # launcher is serialized by the lock; legacy writers must be stopped first.
    recheck = []
    for name, src, dst in plans:
        if name in DIRECTORIES and src.exists():
            inventory(src, dst, shared, recheck)
        elif src in history_snapshots and src.read_bytes() != history_snapshots[src]:
            raise ValueError('history changed during migration; original preserved')
    if any(kind != 'directory' for kind, _, _ in recheck):
        raise ValueError('conversation changed during migration; originals preserved')
    for name, src, dst in plans:
        if exists(src):
            if src.is_dir():
                shutil.rmtree(src)
            else:
                src.unlink()
        src.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        src.symlink_to(os.path.relpath(dst, src.parent))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('profile', type=Path)
    parser.add_argument('shared', type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        # The caller validates profile/shared containment before creating roots.
        args.shared.mkdir(parents=True, exist_ok=True, mode=0o700)
        lock_path = args.shared / '.migration.lock'
        if lock_path.is_symlink():
            raise ValueError('shared migration lock must not be a symlink')
        with lock_path.open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            merge(args.profile, args.shared)
    except (OSError, ValueError, RuntimeError) as exc:
        # No file contents or credentials in diagnostics.
        print('claude-profile: conversation migration refused: ' +
              (str(exc) if isinstance(exc, ValueError) else type(exc).__name__), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
