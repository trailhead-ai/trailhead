"""Tests for the trailhead.vcs provider interface + registry factory.

Contract:
  - get_provider("github") returns a GitHubProvider.
  - get_provider() defaults to github.
  - get_provider("gitlab") (or any unregistered name) raises a legible error
    that names the documented extension point.

The injected runner threading through ``get_provider(name, runner=...)`` is covered by
the merge tests in ``test_vcs_github_pr.py``, which build the provider that way.
"""

from __future__ import annotations

import pytest

from trailhead.vcs import get_provider
from trailhead.vcs.github import GitHubProvider


# ---------------------------------------------------------------------------
# Registry factory
# ---------------------------------------------------------------------------


class TestGetProvider:
    def test_github_returns_github_provider(self) -> None:
        provider = get_provider("github")
        assert isinstance(provider, GitHubProvider)

    def test_default_is_github(self) -> None:
        provider = get_provider()
        assert isinstance(provider, GitHubProvider)

    def test_unknown_name_raises_legible_error(self) -> None:
        with pytest.raises(ValueError) as exc_info:
            get_provider("gitlab")
        msg = str(exc_info.value)
        assert "gitlab" in msg
        # names the documented extension point
        assert "vcs-provider.md" in msg
        # names the registered provider(s) so the fix is obvious
        assert "github" in msg

