"""Pure transformations for tables and comparison charts."""
from __future__ import annotations

from collections import defaultdict
from typing import Any

import pandas as pd

from fpldraft.scoring import calculate_team_live_score, effective_live_stats, live_index, player_indexes


POSITION_NAMES = {1: "GK", 2: "DEF", 3: "MID", 4: "FWD"}


def league_entries(details: dict[str, Any]) -> dict[int, dict[str, Any]]:
    rows = details.get("league_entries") or details.get("entries") or []
    return {
        int(row["id"]): row
        for row in rows
        if isinstance(row, dict) and row.get("id") is not None
    }


def entry_name(row: dict[str, Any]) -> str:
    return str(row.get("entry_name") or row.get("name") or f"Takım {row.get('id', '?')}")


def entry_api_id(row: dict[str, Any]) -> int:
    """Return the Draft entry id used by ``/entry/{id}/...`` endpoints.

    ``league_entries[].id`` is the league-entry id referenced by matches and
    standings; it can differ from ``league_entries[].entry_id``.
    """
    return int(row.get("entry_id") if row.get("entry_id") is not None else row["id"])


def match_rows(details: dict[str, Any]) -> list[dict[str, Any]]:
    matches = details.get("matches") or details.get("league_matches") or []
    return [row for row in matches if isinstance(row, dict)]


def points_trend(details: dict[str, Any], live_scores: dict[int, int] | None = None, current_gw: int | None = None) -> pd.DataFrame:
    entries = league_entries(details)
    rows: list[dict[str, Any]] = []
    for match in match_rows(details):
        gw = _first_int(match, "event", "event_id", "gameweek")
        if gw is None:
            continue
        for side in (1, 2):
            entry_id = _first_int(match, f"league_entry_{side}", f"entry_{side}", f"entry_{side}_id")
            points = _first_int(match, f"league_entry_{side}_points", f"entry_{side}_points", f"points_{side}")
            if entry_id is None:
                continue
            if live_scores and current_gw == gw and entry_id in live_scores and not bool(match.get("finished")):
                points = int(live_scores[entry_id])
            rows.append(
                {
                    "GW": gw,
                    "entry_id": entry_id,
                    "Takım": entry_name(entries.get(entry_id, {"id": entry_id})),
                    "Puan": int(points or 0),
                }
            )
    return pd.DataFrame(rows, columns=["GW", "entry_id", "Takım", "Puan"])


def h2h_results(details: dict[str, Any], gw: int, live_scores: dict[int, int] | None = None) -> pd.DataFrame:
    entries = league_entries(details)
    rows: list[dict[str, Any]] = []
    for match in match_rows(details):
        match_gw = _first_int(match, "event", "event_id", "gameweek")
        if match_gw != int(gw):
            continue
        e1 = _first_int(match, "league_entry_1", "entry_1", "entry_1_id")
        e2 = _first_int(match, "league_entry_2", "entry_2", "entry_2_id")
        if e1 is None or e2 is None:
            continue
        p1 = _first_int(match, "league_entry_1_points", "entry_1_points", "points_1")
        p2 = _first_int(match, "league_entry_2_points", "entry_2_points", "points_2")
        if live_scores and not bool(match.get("finished")):
            if e1 in live_scores:
                p1 = int(live_scores[e1])
            if e2 in live_scores:
                p2 = int(live_scores[e2])
        if bool(match.get("finished")):
            status = "Bitti"
        elif bool(match.get("started")):
            status = "Canlı"
        else:
            status = "Başlamadı"
        rows.append(
            {
                "Ev": entry_name(entries.get(e1, {"id": e1})),
                "Skor": f"{p1 if p1 is not None else '—'} – {p2 if p2 is not None else '—'}",
                "Deplasman": entry_name(entries.get(e2, {"id": e2})),
                "Durum": status,
                "entry_1": e1,
                "entry_2": e2,
                "points_1": p1,
                "points_2": p2,
                "finished": bool(match.get("finished")),
            }
        )
    return pd.DataFrame(rows)


def official_match_points(details: dict[str, Any], gw: int, league_entry_id: int) -> int | None:
    """Return the score recorded by league details for one H2H side."""
    for match in match_rows(details):
        if _first_int(match, "event", "event_id", "gameweek") != int(gw):
            continue
        for side in (1, 2):
            side_id = _first_int(match, f"league_entry_{side}", f"entry_{side}", f"entry_{side}_id")
            if side_id == int(league_entry_id):
                return _first_int(match, f"league_entry_{side}_points", f"entry_{side}_points", f"points_{side}")
    return None


def projected_h2h_table(details: dict[str, Any], gw: int, live_scores: dict[int, int]) -> pd.DataFrame:
    """Project the H2H table by adding the unfinished current matchup."""
    entries = league_entries(details)
    standings = details.get("standings") or []
    records: dict[int, dict[str, Any]] = {}
    for row in standings:
        if not isinstance(row, dict):
            continue
        entry_id = _first_int(row, "league_entry", "entry", "entry_id")
        if entry_id is None:
            continue
        wins = int(_first_int(row, "matches_won", "won") or 0)
        draws = int(_first_int(row, "matches_drawn", "drawn") or 0)
        losses = int(_first_int(row, "matches_lost", "lost") or 0)
        records[entry_id] = {
            "entry_id": entry_id,
            "Takım": entry_name(entries.get(entry_id, {"id": entry_id})),
            "O": wins + draws + losses,
            "G": wins,
            "B": draws,
            "M": losses,
            "TP": int(_first_int(row, "total", "points", "league_points") or (wins * 3 + draws)),
            "PF": int(_first_int(row, "points_for", "total_points", "points_scored") or 0),
            "PA": int(_first_int(row, "points_against", "points_conceded") or 0),
            "Canlı GW": live_scores.get(entry_id),
        }

    # Some classic-scoring Draft leagues omit W/D/L. Add an entry shell so the
    # same view still works and ranks by cumulative fantasy points.
    for entry_id, row in entries.items():
        records.setdefault(
            entry_id,
            {
                "entry_id": entry_id,
                "Takım": entry_name(row),
                "O": 0,
                "G": 0,
                "B": 0,
                "M": 0,
                "TP": 0,
                "PF": 0,
                "PA": 0,
                "Canlı GW": live_scores.get(entry_id),
            },
        )

    current = [row for row in match_rows(details) if _first_int(row, "event", "event_id", "gameweek") == int(gw)]
    for match in current:
        if bool(match.get("finished")):
            continue
        e1 = _first_int(match, "league_entry_1", "entry_1", "entry_1_id")
        e2 = _first_int(match, "league_entry_2", "entry_2", "entry_2_id")
        if e1 not in records or e2 not in records:
            continue
        if e1 not in live_scores or e2 not in live_scores:
            continue
        p1, p2 = int(live_scores[e1]), int(live_scores[e2])
        records[e1]["O"] += 1
        records[e2]["O"] += 1
        records[e1]["PF"] += p1
        records[e2]["PF"] += p2
        records[e1]["PA"] += p2
        records[e2]["PA"] += p1
        if p1 > p2:
            records[e1]["G"] += 1
            records[e2]["M"] += 1
            records[e1]["TP"] += 3
        elif p2 > p1:
            records[e2]["G"] += 1
            records[e1]["M"] += 1
            records[e2]["TP"] += 3
        else:
            records[e1]["B"] += 1
            records[e2]["B"] += 1
            records[e1]["TP"] += 1
            records[e2]["TP"] += 1

    frame = pd.DataFrame(records.values())
    if frame.empty:
        return frame
    has_h2h = bool(frame[["G", "B", "M"]].to_numpy().sum())
    if has_h2h:
        frame = frame.sort_values(["TP", "PF", "Takım"], ascending=[False, False, True])
    else:
        frame["PF"] = frame["PF"] + frame["Canlı GW"]
        frame = frame.sort_values(["PF", "Takım"], ascending=[False, True])
    frame.insert(0, "#", range(1, len(frame) + 1))
    return frame.reset_index(drop=True)


def bench_points_from_picks(picks: dict[str, Any], event_stats: dict[int, int]) -> int:
    history = picks.get("entry_history") if isinstance(picks.get("entry_history"), dict) else {}
    if history.get("points_on_bench") is not None:
        return int(history["points_on_bench"])
    return sum(
        int(event_stats.get(int(row.get("element") or 0), 0))
        for row in picks.get("picks", [])
        if isinstance(row, dict) and int(row.get("position") or 99) > 11
    )


def squad_view(
    picks_payload: dict[str, Any],
    bootstrap: dict[str, Any],
    live_payload: dict[str, Any],
    fixtures: list[dict[str, Any]],
) -> dict[str, Any]:
    """Build compact starting-XI and bench rows with live auto-sub markers."""
    score = calculate_team_live_score(picks_payload, bootstrap, live_payload, fixtures)
    players, names = player_indexes(bootstrap)
    clubs = {
        int(row["id"]): str(row.get("short_name") or row.get("name") or row["id"])
        for row in bootstrap.get("teams", [])
        if isinstance(row, dict) and row.get("id") is not None
    }
    stats = effective_live_stats(bootstrap, live_payload, fixtures)
    available_elements = set(live_index(live_payload))
    subbed_in = set(score.auto_subbed_in)
    subbed_out = set(score.auto_subbed_out)
    starters: list[dict[str, Any]] = []
    bench: list[dict[str, Any]] = []

    for pick in picks_payload.get("picks", []):
        if not isinstance(pick, dict) or pick.get("element") is None:
            continue
        element_id = int(pick["element"])
        player = players.get(element_id, {})
        values = stats.get(element_id, {})
        has_live_data = element_id in available_elements
        element_type = int(player.get("element_type") or 0)
        if element_id in subbed_out:
            status = "⬅ Auto-sub çıktı"
        elif element_id in subbed_in:
            status = "➡ Auto-sub girdi"
        else:
            status = "İlk 11" if int(pick.get("position") or 99) <= 11 else "Yedek"
        row = {
            "Poz.": POSITION_NAMES.get(element_type, "-"),
            "Oyuncu": names.get(element_id, str(element_id)),
            "Kulüp": clubs.get(int(player.get("team") or 0), "-"),
            "Puan": int(values.get("points") or 0) if has_live_data else "—",
            "Dk.": int(values.get("minutes") or 0) if has_live_data else "—",
            "BPS": int(values.get("bps") or 0) if has_live_data else "—",
            "Geçici bonus": int(values.get("live_bonus") or 0) if has_live_data else "—",
            "Durum": status,
            "_position": element_type,
            "_pick_order": int(pick.get("position") or 99),
        }
        (starters if int(pick.get("position") or 99) <= 11 else bench).append(row)

    sort_key = lambda row: (row["_position"], row["_pick_order"])
    starters.sort(key=sort_key)
    bench.sort(key=sort_key)
    visible = ("Poz.", "Oyuncu", "Kulüp", "Puan", "Dk.", "BPS", "Geçici bonus", "Durum")
    return {
        "score": score,
        "points_available": bool(available_elements),
        "starters": [{key: row[key] for key in visible} for row in starters],
        "bench": [{key: row[key] for key in visible} for row in bench],
    }


def normalize_transactions(payload: dict[str, Any] | list[Any]) -> list[dict[str, Any]]:
    rows = payload if isinstance(payload, list) else payload.get("transactions", payload.get("results", []))
    return [row for row in rows if isinstance(row, dict)]


def transfer_efficiency(
    transactions_payload: dict[str, Any] | list[Any],
    event_points: dict[int, dict[int, int]],
    entries: dict[int, dict[str, Any]],
    window: int = 3,
) -> pd.DataFrame:
    """Compare incoming vs outgoing player points over the next ``window`` GWs.

    Initial draft picks and rejected waivers are excluded. This transparent,
    finite window avoids double-counting a player for the rest of the season.
    """
    grouped: dict[int, list[int]] = defaultdict(list)
    for row in normalize_transactions(transactions_payload):
        result = str(row.get("result") or row.get("status") or "").casefold()
        if result and result not in {"a", "accepted", "success", "successful", "processed"}:
            continue
        kind = str(row.get("kind") or row.get("type") or "").casefold()
        if kind in {"d", "draft"}:
            continue
        entry_id = _first_int(row, "entry", "entry_id", "league_entry")
        incoming = _first_int(row, "element_in", "element_in_id", "added", "element")
        outgoing = _first_int(row, "element_out", "element_out_id", "removed")
        event = _first_int(row, "event", "event_id", "gameweek")
        if None in (entry_id, incoming, outgoing, event):
            continue
        net = 0
        evaluated = False
        for gw in range(int(event), int(event) + int(window)):
            points = event_points.get(gw)
            if points is None:
                continue
            net += int(points.get(int(incoming), 0)) - int(points.get(int(outgoing), 0))
            evaluated = True
        if evaluated:
            grouped[int(entry_id)].append(net)

    rows: list[dict[str, Any]] = []
    for entry_id, entry in entries.items():
        nets = grouped.get(entry_id, [])
        rows.append(
            {
                "entry_id": entry_id,
                "Takım": entry_name(entry),
                "Net transfer puanı": sum(nets),
                "Olumlu transfer %": round(100 * sum(value > 0 for value in nets) / len(nets), 1) if nets else 0.0,
                "Değerlendirilen işlem": len(nets),
            }
        )
    return pd.DataFrame(rows)


def _first_int(row: dict[str, Any], *keys: str) -> int | None:
    for key in keys:
        value = row.get(key)
        if value is not None and str(value).lstrip("-").isdigit():
            return int(value)
    return None
