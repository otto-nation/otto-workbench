"""Which GitHub repository a bare-repo container's `origin` names, without asking GitHub.

`repo_target(container)` reads `git config --get remote.origin.url` in the container and answers
with a `RepoTarget`: the `owner/name` slug when the URL is a github.com remote, else a `reason` the
repository is skipped for. It spends no network and no GraphQL.

Not `gh.client.repo_slug`, which asks GraphQL and can sleep through an eight-minute retry ladder; and
not `gh.owner_targets.remote_owner`, which for an ssh remote it does not recognise returns the default
host, so `git@gitlab.com:a/b.git` would read as GitHub and a lookup of that owner and name could hit
an unrelated repository. Here the host is decided explicitly: it is `github.com` or `ssh.github.com`,
or the URL is ssh and `ssh -G` resolves its alias to one of those. A recognised host is never resolved.

GitHub Enterprise hosts are skipped (`# ceiling:` in the module).

Public: `GITHUB_HOSTS`, `RepoTarget`, `repo_target`.
"""

# doc-group: platform

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import git.client
import git.remote_url

GITHUB_HOSTS = frozenset({"github.com", "ssh.github.com"})

_SLUG_SEGMENTS = 2


@dataclass(frozen=True)
class RepoTarget:
    """The repository to ask about, or why there is none (`reason` set, `slug` empty)."""

    slug: str = ""
    reason: str = ""

    @property
    def ok(self) -> bool:
        return bool(self.slug)


def _is_github(url: str, parsed: git.remote_url.RemoteUrl) -> bool:
    if parsed.host in GITHUB_HOSTS:
        return True
    if not parsed.ssh:
        return False
    return git.remote_url.ssh_hostname(git.remote_url.ssh_alias(url)) in GITHUB_HOSTS


def repo_target(container: Path) -> RepoTarget:
    """The GitHub repository *container*'s `origin` names, or the reason it names none."""
    read = git.client.run("config", "--get", "remote.origin.url", cwd=container)
    url = read.stdout.strip() if read.ok else ""
    if not url:
        return RepoTarget(reason="no origin remote")
    parsed = git.remote_url.parse(url)
    if not parsed.hosted:
        return RepoTarget(reason=f"origin {url} is a local path")
    # ceiling: GitHub Enterprise hosts are skipped. Upgrade trigger: once a repo with workspace
    # documents lives on GHES, make gh.budget's latches host-keyed and give gh.client.api a hostname.
    if not _is_github(url, parsed):
        return RepoTarget(reason=f"origin {url} is not on github.com")
    segments = parsed.path.strip("/").removesuffix(".git").split("/")
    if len(segments) != _SLUG_SEGMENTS or not all(segments):
        return RepoTarget(reason=f"origin {url} does not name owner/repo")
    return RepoTarget(slug="/".join(segments))
