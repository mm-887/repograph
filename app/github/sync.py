import logging
import os
import shutil
import stat
import sys
import tempfile
from git import Repo
from git.exc import GitCommandError
from app import config
from app.github.repo_ref import RepoRef, checkout_path, parse_repo_url

log = logging.getLogger(__name__)


class CloneError(Exception):
    pass


class RepoAlreadyExists(CloneError):
    def __init__(self, ref: RepoRef, path: str):
        super().__init__(f"Repo {ref.owner}/{ref.repo} already exists")
        self.ref = ref
        self.path = path


class SuspiciousCheckout(CloneError):
    """A folder exists at the checkout path but is not a git checkout. It is reported, never deleted."""
    def __init__(self, ref: RepoRef, path: str):
        super().__init__(f"{ref.owner}/{ref.repo} exists but is not a valid git checkout")
        self.ref = ref
        self.path = path


class CloneFailed(CloneError):
    """The message is sanitized (no git stderr or local paths)."""


def _rmtree(path: str):
    # git writes read-only files under .git/objects, which a plain rmtree cannot remove on Windows.
    def clear_and_retry(func, p, *_):
        try:
            os.chmod(p, stat.S_IWRITE)
            func(p)
        except OSError:
            pass

    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=clear_and_retry)
    else:
        shutil.rmtree(path, onerror=clear_and_retry)
    if os.path.exists(path):
        log.warning("Temporary clone left behind: %s", path)


def clone_repo(repo_url: str):
    ref = parse_repo_url(repo_url)
    final = checkout_path(ref)

    if os.path.exists(final):
        if os.path.isfile(os.path.join(final, ".git", "HEAD")):
            raise RepoAlreadyExists(ref, final)
        raise SuspiciousCheckout(ref, final)

    os.makedirs(config.TMP_DIR, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix=f"{ref.owner}_{ref.repo}-", dir=config.TMP_DIR)
    try:
        Repo.clone_from(ref.url + ".git", tmp)
    except GitCommandError:
        _rmtree(tmp)
        raise CloneFailed(f"Could not clone {ref.owner}/{ref.repo}: repository not found, private, or unreachable")
    except Exception:
        _rmtree(tmp)
        raise CloneFailed("Clone failed")
    except BaseException:
        _rmtree(tmp)
        raise

    try:
        os.makedirs(os.path.dirname(final), exist_ok=True)
        os.rename(tmp, final)
    except OSError:
        _rmtree(tmp)
        raise CloneFailed("Clone failed")
    return final, ref.owner, ref.repo
