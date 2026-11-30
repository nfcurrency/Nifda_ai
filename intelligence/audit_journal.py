import csv
from pathlib import Path

from intelligence.persistence import BiasChangeEvent
from intelligence.synthesis import NIFDASynthesisSnapshot


AUDIT_CSV_HEADERS: tuple[str, ...] = (
    "timestamp_utc",
    "session",
    "event_category",
    "symbol",
    "asset_class",
    "previous_bias",
    "bias",
    "conviction",
    "conviction_tier",
    "alignment",
    "strongest_ccy",
    "weakest_ccy",
    "driver",
    "notes",
)


class AuditJournal:
    """
    Append-only CSV audit ledger for tracking NIFDA AI fundamental bias flips,
    high-conviction triggers, and session snapshots in Notion or Excel.
    """

    def __init__(self, state_dir: str = ".nifda_state"):
        self.state_dir = Path(state_dir)
        self.journal_file = self.state_dir / "signal_audit_journal.csv"

    def record_cycle(
        self,
        snapshot: NIFDASynthesisSnapshot,
        changes: list[BiasChangeEvent],
        session: str,
    ) -> int:
        """
        Append all detected BiasChangeEvent records from a poll cycle to the
        CSV journal. Returns the number of rows written.
        """
        if not changes:
            return 0

        self.state_dir.mkdir(parents=True, exist_ok=True)
        write_header = not self.journal_file.exists()

        rows_written = 0
        with self.journal_file.open("a", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=AUDIT_CSV_HEADERS)
            if write_header:
                writer.writeheader()

            for change in changes:
                inst = snapshot.get(change.symbol)
                asset_class = inst.asset_class if inst else "UNKNOWN"
                tier = inst.conviction_tier if inst else "HIGH"
                driver = inst.primary_driver if inst else ""

                writer.writerow(
                    {
                        "timestamp_utc": snapshot.timestamp.strftime("%Y-%m-%d %H:%M:%S"),
                        "session": session,
                        "event_category": change.change_type,
                        "symbol": change.symbol,
                        "asset_class": asset_class,
                        "previous_bias": change.previous_bias,
                        "bias": change.current_bias,
                        "conviction": f"{change.current_conviction:.2f}",
                        "conviction_tier": tier,
                        "alignment": change.alignment,
                        "strongest_ccy": snapshot.matrix.strongest_currency,
                        "weakest_ccy": snapshot.matrix.weakest_currency,
                        "driver": driver,
                        "notes": change.summary,
                    }
                )
                rows_written += 1

        return rows_written

    def export_snapshot_csv(
        self,
        snapshot: NIFDASynthesisSnapshot,
        session: str,
        output_path: str | None = None,
    ) -> Path:
        """
        Export a full point-in-time matrix across all tracked instruments
        to a standalone CSV file for Notion or Excel import.
        """
        target = (
            Path(output_path)
            if output_path
            else self.state_dir / "latest_desk_matrix.csv"
        )
        target.parent.mkdir(parents=True, exist_ok=True)

        with target.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=AUDIT_CSV_HEADERS)
            writer.writeheader()

            for inst in snapshot.instruments.values():
                writer.writerow(
                    {
                        "timestamp_utc": snapshot.timestamp.strftime("%Y-%m-%d %H:%M:%S"),
                        "session": session,
                        "event_category": "SNAPSHOT",
                        "symbol": inst.symbol,
                        "asset_class": inst.asset_class,
                        "previous_bias": inst.structural_bias,
                        "bias": inst.final_bias,
                        "conviction": f"{inst.conviction:.2f}",
                        "conviction_tier": inst.conviction_tier,
                        "alignment": inst.alignment,
                        "strongest_ccy": snapshot.matrix.strongest_currency,
                        "weakest_ccy": snapshot.matrix.weakest_currency,
                        "driver": inst.primary_driver,
                        "notes": inst.interpretation,
                    }
                )

        return target

    def read_entries(self) -> list[dict[str, str]]:
        """Read all logged entries from the CSV audit journal."""
        if not self.journal_file.exists():
            return []
        with self.journal_file.open("r", newline="", encoding="utf-8") as handle:
            return list(csv.DictReader(handle))