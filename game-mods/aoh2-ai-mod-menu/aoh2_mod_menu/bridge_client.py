"""HTTP client for the in-game Age of History II Nashorn Mod Bridge."""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional


class BridgeClient:
    def __init__(self, base_url: str = "http://127.0.0.1:47202"):
        self.base_url = base_url.rstrip("/")

    def _get(self, path: str, timeout: float = 2.0) -> Dict[str, Any]:
        req = urllib.request.Request(f"{self.base_url}{path}", method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _post(self, path: str, payload: Dict[str, Any], timeout: float = 6.0) -> Dict[str, Any]:
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}{path}",
            data=data,
            headers={"Content-Type": "application/json; charset=utf-8"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def ping(self) -> Optional[Dict[str, Any]]:
        try:
            return self._get("/ping", timeout=0.6)
        except Exception:
            return None

    def health(self) -> Dict[str, Any]:
        try:
            return self._get("/health", timeout=1.0)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def get_status(self) -> Dict[str, Any]:
        try:
            return self._get("/status", timeout=2.5)
        except Exception as exc:
            return {"connected": False, "inCampaign": False, "error": str(exc)}

    def inspect(
        self,
        inspect_type: str,
        q: str = "",
        item_id: Optional[int] = None,
        civ_id: Optional[int] = None,
        limit: int = 30,
    ) -> Dict[str, Any]:
        params: Dict[str, Any] = {"type": inspect_type, "limit": limit}
        if q:
            params["q"] = q
        if item_id is not None:
            params["id"] = item_id
        if civ_id is not None:
            params["civId"] = civ_id
        qs = urllib.parse.urlencode(params)
        try:
            return self._get(f"/inspect?{qs}", timeout=3.5)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def run_actions(self, actions: List[Dict[str, Any]], toast: str = "") -> Dict[str, Any]:
        try:
            return self._post("/action", {"actions": actions, "toast": toast}, timeout=6.0)
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            return {"ok": False, "error": f"HTTP {exc.code}: {body}"}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
