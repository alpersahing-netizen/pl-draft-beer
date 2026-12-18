"""Small, defensive client for the unofficial public FPL Draft API."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Any, Iterable

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


class DraftAPIError(RuntimeError):
    """Raised when the Draft API cannot satisfy a request."""


@dataclass(frozen=True)
class ResolvedLeague:
    id: int
    name: str
    details: dict[str, Any]


class DraftAPI:
    """Read-only client for endpoints used by the official Draft front end.

    The service is public but undocumented. All parsing in the app is therefore
    deliberately tolerant of small response-shape changes.
    """

    def __init__(self, base_url: str | None = None, timeout: int = 20) -> None:
        self.base_url = (base_url or os.getenv("FPL_DRAFT_API_BASE") or "https://draft.premierleague.com/api").rstrip("/")
        self.timeout = timeout
        self.session = requests.Session()
        retry = Retry(
            total=3,
            connect=3,
            read=3,
            backoff_factor=0.5,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=frozenset({"GET"}),
            respect_retry_after_header=True,
        )
        self.session.mount("https://", HTTPAdapter(max_retries=retry))
        self.session.headers.update(
            {
                "Accept": "application/json",
                "User-Agent": "PL-Draft-Beer-Live/1.0 (+Streamlit; read-only)",
                "Referer": "https://draft.premierleague.com/",
            }
        )

    def get(self, path: str, *, allow_404: bool = False) -> dict[str, Any] | list[Any] | None:
        url = f"{self.base_url}/{path.lstrip('/')}"
        try:
            response = self.session.get(url, timeout=self.timeout)
        except requests.RequestException as exc:
            raise DraftAPIError(f"Draft API bağlantısı kurulamadı: {exc}") from exc
        if response.status_code == 404 and allow_404:
            return None
        try:
            response.raise_for_status()
        except requests.HTTPError as exc:
            detail = _safe_error_detail(response)
            suffix = f": {detail}" if detail else "."
            raise DraftAPIError(f"Draft API {response.status_code} döndürdü ({path}){suffix}") from exc
        try:
            return response.json()
        except ValueError as exc:
            raise DraftAPIError(f"Draft API JSON yerine beklenmeyen içerik döndürdü ({path}).") from exc

    def bootstrap(self) -> dict[str, Any]:
        return _as_dict(self.get("bootstrap-static"))

    def game(self) -> dict[str, Any]:
        return _as_dict(self.get("game"))

    def live_event(self, event: int) -> dict[str, Any]:
        return _as_dict(self.get(f"event/{int(event)}/live"))

    def live_fixtures(self, live_payload: dict[str, Any]) -> list[dict[str, Any]]:
        """Read the GW fixtures embedded in ``event/{gw}/live``.

        Draft does not expose the classic game's ``fixtures?event=`` route.
        Current responses use ``fixtures``; the extra aliases make this
        tolerant of small seasonal response-shape changes.
        """
        for key in ("fixtures", "matches"):
            rows = live_payload.get(key)
            if isinstance(rows, list):
                return [row for row in rows if isinstance(row, dict)]
            if isinstance(rows, dict):
                return [row for row in rows.values() if isinstance(row, dict)]
        event = live_payload.get("event")
        if isinstance(event, dict):
            for key in ("fixtures", "matches"):
                rows = event.get(key)
                if isinstance(rows, list):
                    return [row for row in rows if isinstance(row, dict)]
        return []

    def league_details(self, league_id: int) -> dict[str, Any]:
        return _as_dict(self.get(f"league/{int(league_id)}/details"))

    def element_status(self, league_id: int) -> dict[str, Any] | list[Any]:
        return self.get(f"league/{int(league_id)}/element-status") or {}

    def transactions(self, league_id: int) -> dict[str, Any] | list[Any]:
        # The first path is the current official-front-end route. The fallback
        # covers older seasons without making the rest of the app season-aware.
        for path in (
            f"draft/league/{int(league_id)}/transactions",
            f"league/{int(league_id)}/transactions",
        ):
            result = self.get(path, allow_404=True)
            if result is not None:
                return result
        return {"transactions": []}

    def entry_picks(self, entry_id: int, event: int) -> dict[str, Any]:
        return _as_dict(self.get(f"entry/{int(entry_id)}/event/{int(event)}"))

    def entry_public_payloads(self, entry_id: int) -> list[dict[str, Any]]:
        payloads: list[dict[str, Any]] = []
        # Different Draft seasons have exposed the entry envelope under one or
        # more of these routes. Trying all three is cheap and keeps deployment
        # resilient to a route moving again.
        for path in (
            f"entry/{int(entry_id)}/public",
            f"entry/{int(entry_id)}",
            f"entry/{int(entry_id)}/leagues",
        ):
            payload = self.get(path, allow_404=True)
            if isinstance(payload, dict):
                payloads.append(payload)
        return payloads

    def resolve_league_from_entry(self, entry_id: int, expected_name: str | None = None) -> ResolvedLeague:
        """Resolve and verify a Draft league from an entry/team id.

        Resolution is never accepted solely from an id in the entry envelope:
        every candidate is opened through ``league/{id}/details`` and must
        actually contain the supplied entry id.
        """
        payloads = self.entry_public_payloads(entry_id)
        if not payloads:
            raise DraftAPIError(
                f"Takım {entry_id} bu sezonun herkese açık Draft API'sinde bulunamadı. "
                "Draft takım kimlikleri sezon başında değişebilir."
            )

        candidates: dict[int, str | None] = {}
        for payload in payloads:
            for league_id, league_name in _extract_league_candidates(payload):
                candidates[league_id] = league_name or candidates.get(league_id)

        verified: list[ResolvedLeague] = []
        for league_id in candidates:
            details = self.get(f"league/{league_id}/details", allow_404=True)
            if not isinstance(details, dict):
                continue
            entries = details.get("league_entries") or details.get("entries") or []
            entry_ids = {
                int(row.get("entry_id") if row.get("entry_id") is not None else row.get("id"))
                for row in entries
                if isinstance(row, dict) and (row.get("entry_id") is not None or row.get("id") is not None)
            }
            if int(entry_id) not in entry_ids:
                continue
            league = details.get("league") if isinstance(details.get("league"), dict) else {}
            name = str(league.get("name") or candidates.get(league_id) or f"Lig {league_id}")
            verified.append(ResolvedLeague(int(league_id), name, details))

        if not verified:
            raise DraftAPIError(
                f"Takım {entry_id} bulundu ancak bağlı lig, Draft API yanıtından doğrulanamadı. "
                "Kenar çubuğundaki manuel lig ID alanını kullanabilirsiniz."
            )

        if expected_name:
            wanted = expected_name.casefold().strip()
            exact = [league for league in verified if league.name.casefold().strip() == wanted]
            if exact:
                return exact[0]
        return verified[0]


def _as_dict(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise DraftAPIError("Draft API yanıt biçimi değişmiş görünüyor; nesne bekleniyordu.")
    return value


def _as_list_of_dicts(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, list):
        return [row for row in value if isinstance(row, dict)]
    if isinstance(value, dict):
        for key in ("fixtures", "results", "data"):
            rows = value.get(key)
            if isinstance(rows, list):
                return [row for row in rows if isinstance(row, dict)]
    raise DraftAPIError("Draft API yanıt biçimi değişmiş görünüyor; liste bekleniyordu.")


def _safe_error_detail(response: requests.Response) -> str:
    """Return a short JSON/plain API message, never an HTML error page."""
    content_type = response.headers.get("content-type", "").casefold()
    if "json" in content_type:
        try:
            payload = response.json()
        except ValueError:
            return ""
        if isinstance(payload, dict):
            detail = payload.get("detail") or payload.get("message") or payload.get("error")
            if isinstance(detail, str):
                return re.sub(r"\s+", " ", detail).strip()[:180]
    if "text/plain" in content_type:
        text = response.text.strip()
        if text and "<html" not in text.casefold() and "<!doctype" not in text.casefold():
            return re.sub(r"\s+", " ", text)[:180]
    return ""


def _extract_league_candidates(payload: dict[str, Any]) -> Iterable[tuple[int, str | None]]:
    """Yield league ids only when their JSON context is league-like."""
    seen: set[int] = set()

    def walk(value: Any, context: str = "") -> Iterable[tuple[int, str | None]]:
        if isinstance(value, dict):
            lower = {str(k).lower(): v for k, v in value.items()}
            league_context = "league" in context or any("league" in key for key in lower)
            if league_context:
                raw_id = lower.get("league_id", lower.get("id"))
                if raw_id is not None and str(raw_id).isdigit():
                    league_id = int(raw_id)
                    if league_id not in seen:
                        seen.add(league_id)
                        name = lower.get("name") or lower.get("league_name")
                        yield league_id, str(name) if name else None
                for key in ("url", "href", "web_link"):
                    text = lower.get(key)
                    if isinstance(text, str):
                        match = re.search(r"/league/(\d+)", text)
                        if match:
                            league_id = int(match.group(1))
                            if league_id not in seen:
                                seen.add(league_id)
                                yield league_id, None
            for key, child in value.items():
                yield from walk(child, f"{context}.{str(key).lower()}")
        elif isinstance(value, list):
            for child in value:
                yield from walk(child, context)
        elif "league" in context and str(value).isdigit():
            league_id = int(value)
            if league_id not in seen:
                seen.add(league_id)
                yield league_id, None

    yield from walk(payload)
