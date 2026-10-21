"""Per-repository exclusion for clone and index operations.

The lock lives in process memory, so it only coordinates threads of one backend process. It does not
coordinate multiple uvicorn workers or the separate MCP server process.
"""
import threading
from contextlib import contextmanager
from app.github.repo_ref import RepoRef

_guard = threading.Lock()
_busy = set()


class RepoBusy(Exception):
    """Another clone or index is already running for this repository."""
    def __init__(self, ref: RepoRef):
        super().__init__(f"{ref.owner}/{ref.repo} is already being cloned or indexed")
        self.ref = ref


def _key(ref: RepoRef):
    # Windows paths and GitHub names are case-insensitive, so Foo/Bar and foo/bar share one checkout.
    return (ref.owner.casefold(), ref.repo.casefold())


@contextmanager
def repo_operation(ref: RepoRef):
    """Non-blocking: raises RepoBusy if the repository is taken, and always releases on exit."""
    key = _key(ref)
    with _guard:
        if key in _busy:
            raise RepoBusy(ref)
        _busy.add(key)
    try:
        yield
    finally:
        with _guard:
            _busy.discard(key)
