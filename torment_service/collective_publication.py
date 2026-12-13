"""Existing collective files: coordinated prefix publication, not a new store.

A known failure before replacement remains fail-soft where the original caller
allows it. A conflicting or unreadable successor is uncertain and must recover.
"""
from contextlib import contextmanager
from pathlib import Path
import json
import os
import threading

from .atomic_publication import (
    PublicationConflict, _replacement_lock, _replace_if_exact_predecessor_locked,
    publish_if_absent,
)

_locks = {}
_guard = threading.Lock()
_held = threading.local()


@contextmanager
def collective_publication_scope(base):
    base = Path(base).resolve()
    with _guard:
        lock = _locks.setdefault(str(base), threading.RLock())
    with lock:
        held = getattr(_held, 'paths', set())
        if str(base) in held:
            yield
            return
        with _replacement_lock(base / 'collective-publication'):
            _held.paths = held | {str(base)}
            try:
                yield
            finally:
                _held.paths = held


def jsonl_bytes(value):
    return (json.dumps(value, separators=(',', ':')) + os.linesep).encode('utf-8')


def publish_row(path, value, *, identity=None, encoded=None, fail_soft=False, guard=None):
    """Preserve the entire prefix; resume only this exact row identity.

    Direct calls pass no identity and therefore remain independent appends.
    Recovery uses an original UUID (and tracker type), never content matching.
    Every writer of these files participates in the same file rendezvous.
    """
    path = Path(path)
    row = jsonl_bytes(value) if encoded is None else encoded
    with _replacement_lock(path):
        if guard is not None and Path(guard()) != path:
            raise PublicationConflict('collective publication sink was redirected')
        if path.is_symlink():
            raise PublicationConflict('collective sink must not be a symlink')
        before = path.read_bytes() if path.exists() else None
        prefix = before or b''
        matches = []
        for line in prefix.splitlines():
            if not line.strip():
                continue
            try:
                previous = json.loads(line)
            except (ValueError, UnicodeError) as exc:
                raise PublicationConflict('collective publication has a malformed historical row') from exc
            if not isinstance(previous, dict):
                raise PublicationConflict('collective publication row is not a record')
            if identity and all(previous.get(key) == value.get(key) for key in identity):
                matches.append((previous, line))
        if matches:
            if len(matches) != 1 or matches[0] != (value, row.rstrip(b'\r\n')):
                raise PublicationConflict('collective publication identity conflicts')
            return {'status': 'PUBLISHED', 'already_present': True}
        separator = b'' if not prefix or prefix.endswith(b'\n') else os.linesep.encode()
        after = prefix + separator + row
        try:
            if before is None:
                publish_if_absent(path, after)
            else:
                _replace_if_exact_predecessor_locked(path, before, after)
            if path.read_bytes() != after:
                raise PublicationConflict('collective publication successor differs')
        except OSError as exc:
            # Under the same file lock an exact predecessor proves no effect.
            # An exact successor proves publication despite a late flush error.
            try:
                actual = path.read_bytes() if path.exists() else None
            except OSError as unreadable:
                raise PublicationConflict('collective publication outcome uncertain') from unreadable
            if actual == after:
                return {'status': 'PUBLISHED', 'already_present': False,
                        'late_error': type(exc).__name__}
            if actual != before or not fail_soft:
                raise
            return {'status': 'FAILED', 'error': type(exc).__name__,
                    'reason': 'verified original file; no publication effect'}
        return {'status': 'PUBLISHED', 'already_present': False}


def verify_row(path, value, identity, encoded=None, guard=None):
    """An acknowledged effect must still exist; never rebuild a lost prefix."""
    path = Path(path)
    expected = (jsonl_bytes(value) if encoded is None else encoded).rstrip(b'\r\n')
    with _replacement_lock(path):
        if guard is not None and Path(guard()) != path:
            raise PublicationConflict('acknowledged collective sink was redirected')
        if path.is_symlink() or not path.is_file():
            raise PublicationConflict('acknowledged collective publication is missing')
        found = []
        for line in path.read_bytes().splitlines():
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except (ValueError, UnicodeError) as exc:
                raise PublicationConflict('acknowledged collective log is malformed') from exc
            if not isinstance(row, dict):
                raise PublicationConflict('acknowledged collective log row differs')
            if all(row.get(k) == value.get(k) for k in identity):
                found.append(line)
        if found != [expected]:
            raise PublicationConflict('acknowledged collective publication differs')


def read_rows(path):
    """Coordinate Windows reader handles with atomic replacement."""
    path = Path(path)
    if not path.parent.exists():
        return []
    with _replacement_lock(path):
        try:
            raw = path.read_text(encoding='utf-8')
        except FileNotFoundError:
            return []
    rows = []
    for line in raw.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows
