"""Provider-agnostic VCS interface (the seam portage builds on).

A ``Provider`` exposes one surface, ``pr``, whose one method merges a camp
group's pull requests in dependency order. ``GitHubProvider`` implements it
against GitHub.

The interface is GitHub-agnostic by construction: a second backend (GitLab via
``glab``/REST) maps onto the same method. See ``trailhead/docs/vcs-provider.md``
for the GitLab mapping and the documented extension point.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Sequence


class PRSurface(ABC):
    """Merge pull/merge requests."""

    @abstractmethod
    def merge(
        self,
        pr_pairs: Sequence[Any],
        manifest_path: str,
        *,
        toml_path: str | None = None,
    ) -> dict[str, Any]:
        """Merge PRs in the group's merge order, after checking each is mergeable."""


class Provider(ABC):
    """Provider-agnostic VCS backend."""

    pr: PRSurface
