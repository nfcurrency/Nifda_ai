from dataclasses import dataclass, field

from intelligence.release import ReleaseResult


@dataclass
class MacroContext:
    """
    Combined macroeconomic context from multiple economic releases.

    MacroContext is append-only to preserve the complete historical
    audit trail. Revisions and newer prints are resolved via
    active_releases() so downstream scorers evaluate the latest
    observation per indicator without double-counting.
    """

    releases: list[ReleaseResult] = field(default_factory=list)

    def add_release(self, release: ReleaseResult) -> None:
        """Append a standardized economic release to the context."""
        self.releases.append(release)

    def add_releases(
        self,
        releases: list[ReleaseResult],
    ) -> None:
        """Append multiple standardized releases to the context."""
        self.releases.extend(releases)

    def release_count(self) -> int:
        """Return total number of historical releases stored in context."""
        return len(self.releases)

    def latest_release(self) -> ReleaseResult | None:
        """Return the most recent release across all indicators, if one exists."""
        if not self.releases:
            return None

        return max(
            enumerate(self.releases),
            key=lambda item: (item[1].timestamp, item[0]),
        )[1]

    def releases_by_indicator(
        self,
        indicator_id: str,
    ) -> list[ReleaseResult]:
        """Return all historical releases belonging to an indicator."""
        return [
            release
            for release in self.releases
            if release.indicator_id == indicator_id
        ]

    def releases_by_currency(
        self,
        currency: str,
    ) -> list[ReleaseResult]:
        """Return all historical releases belonging to a currency."""
        target = currency.upper()
        return [
            release
            for release in self.releases
            if release.currency.upper() == target
        ]

    def active_releases(self) -> list[ReleaseResult]:
        """
        Resolve the single latest observation per indicator_id while
        preserving append-only history in self.releases.
        """
        latest: dict[str, tuple[int, ReleaseResult]] = {}
        for idx, release in enumerate(self.releases):
            existing = latest.get(release.indicator_id)
            if existing is None:
                latest[release.indicator_id] = (idx, release)
            else:
                prev_idx, prev_rel = existing
                if (release.timestamp, idx) >= (prev_rel.timestamp, prev_idx):
                    latest[release.indicator_id] = (idx, release)
        return [item[1] for item in latest.values()]

    def context_for_currency(
        self,
        currency: str,
    ) -> "MacroContext":
        """Return a scoped MacroContext containing only releases for the given currency."""
        return MacroContext(releases=self.releases_by_currency(currency))