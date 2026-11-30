import json
import os
from typing import Any
from urllib.request import Request, urlopen

from intelligence.market_levels import InstrumentPlaybook
from intelligence.persistence import BiasChangeEvent
from intelligence.synthesis import NIFDASynthesisSnapshot


NOTION_PAGES_URL = "https://api.notion.com/v1/pages"
NOTION_DB_URL = "https://api.notion.com/v1/databases"
NOTION_VERSION = "2022-06-28"


class NotionJournalSync:
    """
    Pushes NIFDA AI high-conviction triggers and bias flips into a Notion
    Trading Journal database using Notion's REST API.
    """

    def __init__(
        self,
        api_key: str | None = None,
        database_id: str | None = None,
        timeout_seconds: float = 8.0,
    ):
        self.api_key = api_key if api_key is not None else os.getenv("NOTION_API_KEY", "").strip()
        self.database_id = database_id if database_id is not None else os.getenv("NOTION_DATABASE_ID", "").strip()
        self.timeout_seconds = timeout_seconds
        self._cached_title_prop: str | None = None

    def is_configured(self) -> bool:
        return bool(self.api_key and self.database_id)

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Notion-Version": NOTION_VERSION,
        }

    def resolve_title_property_name(self) -> str:
        """
        Inspect the target Notion database schema once to find its exact title
        column name (e.g. 'Name', 'Pair', or 'Setup') so page creation never fails.
        """
        if self._cached_title_prop:
            return self._cached_title_prop
        if not self.is_configured():
            return "Name"

        try:
            req = Request(f"{NOTION_DB_URL}/{self.database_id}", headers=self._headers())
            with urlopen(req, timeout=self.timeout_seconds) as resp:
                db_meta = json.loads(resp.read().decode("utf-8"))
            for prop_name, prop_cfg in db_meta.get("properties", {}).items():
                if prop_cfg.get("type") == "title":
                    self._cached_title_prop = prop_name
                    return prop_name
        except Exception:
            pass

        self._cached_title_prop = "Name"
        return "Name"

    def build_page_payload(
        self,
        snapshot: NIFDASynthesisSnapshot,
        change: BiasChangeEvent,
        session: str,
        playbook: InstrumentPlaybook | None = None,
        title_property: str = "Name",
    ) -> dict[str, Any]:
        inst = snapshot.get(change.symbol)
        driver = inst.primary_driver if inst else ""
        price_line = (
            f"Spot: {playbook.price_formatted} ({playbook.price_zone}) | Watch: {playbook.watch_levels}"
            if playbook
            else "Spot: N/A"
        )
        plan_line = playbook.playbook if playbook else change.summary

        entry_title = (
            f"[{session}] {change.symbol} — {change.current_bias} "
            f"({change.current_conviction:.2f}, {change.alignment})"
        )

        lines = [
            f"Timestamp (UTC): {snapshot.timestamp.strftime('%Y-%m-%d %H:%M UTC')}",
            f"Event: {change.change_type} ({change.previous_bias} -> {change.current_bias})",
            f"Macro Pair: Strongest={snapshot.matrix.strongest_currency} | Weakest={snapshot.matrix.weakest_currency}",
            price_line,
            f"Playbook: {plan_line}",
            f"Driver: {driver}",
        ]

        children = [
            {
                "object": "block",
                "type": "paragraph",
                "paragraph": {
                    "rich_text": [{"type": "text", "text": {"content": line}}],
                },
            }
            for line in lines
        ]

        return {
            "parent": {"database_id": self.database_id},
            "properties": {
                title_property: {
                    "title": [{"text": {"content": entry_title}}],
                }
            },
            "children": children,
        }

    def post_page(self, payload: dict[str, Any]) -> bool:
        if not self.is_configured():
            return False
        body = json.dumps(payload).encode("utf-8")
        req = Request(NOTION_PAGES_URL, data=body, headers=self._headers(), method="POST")
        with urlopen(req, timeout=self.timeout_seconds) as resp:
            return 200 <= resp.status < 300

    def sync_changes(
        self,
        snapshot: NIFDASynthesisSnapshot,
        changes: list[BiasChangeEvent],
        session: str,
        playbooks: dict[str, InstrumentPlaybook] | None = None,
    ) -> int:
        if not self.is_configured() or not changes:
            return 0

        title_prop = self.resolve_title_property_name()
        synced = 0
        for change in changes:
            pb = playbooks.get(change.symbol) if playbooks else None
            payload = self.build_page_payload(
                snapshot=snapshot,
                change=change,
                session=session,
                playbook=pb,
                title_property=title_prop,
            )
            try:
                if self.post_page(payload):
                    synced += 1
            except Exception:
                continue
        return synced