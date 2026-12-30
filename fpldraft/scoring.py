"""Live point, provisional bonus and automatic-substitution calculations.

Canlı skor, livefpltables mantığıyla *tahmini* otomatik değişiklik içerir:
maçı başlamış ama dakika almamış ilk 11 oyuncusu "İlk 11'de yok" sayılır ve
uygun ilk yedekle (dakika almış ya da maçı henüz başlamamış) yer değiştirir.
Oyuncu sonradan oyuna girerse değişiklik kendiliğinden geri alınır.

Maç bitti sayılması: FPL, son düdükte ``finished_provisional`` = True yapar;
``finished`` ise bonuslar onaylanınca (saatler sonra) True olur. İkisinden biri
True ise maç bitmiş kabul edilir.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Any

MIN_FORMATION = {2: 3, 3: 2, 4: 1}  # DEF, MID, FWD
MAX_FORMATION = {1: 1, 2: 5, 3: 5, 4: 3}

# Oyuncu durumları
DONE = "done"            # takımının bu GW maç(lar)ı bitti ve oynadı
LIVE = "live"            # maçı sürüyor ve sahada / oynadı
NOT_IN_XI = "not_in_xi"  # maçı başladı ama henüz dakika yok (ilk 11'de değil)
UPCOMING = "upcoming"    # maçı henüz başlamadı
NO_SHOW = "no_show"      # maç(lar)ı bitti, hiç oynamadı
NO_FIXTURE = "no_fixture"  # bu GW maçı yok


@dataclass(frozen=True)
class TeamLiveScore:
    points: int
    bench_points: int
    substitutions: tuple[str, ...]
    provisional_bonus_players: int
    auto_subbed_in: tuple[int, ...] = ()
    auto_subbed_out: tuple[int, ...] = ()
    # --- canlı durum (ilk 11, değişikliklerden sonra) ---
    confirmed_points: int | None = None        # sadece kesinleşmiş auto-sub'larla puan
    projected_subs: tuple[int, ...] = ()       # tahmini (henüz kesin olmayan) giren/çıkan oyuncular
    played: int = 0                            # maçı bitti
    playing: int = 0                           # şu an maçı sürüyor
    to_play: int = 0                           # maçı başlamadı
    not_playing: int = 0                       # oynamayacak (yedeği de yok)


def is_finished(fixture: dict[str, Any]) -> bool:
    """Son düdük çaldıysa True (bonus onayını beklemez)."""
    return bool(fixture.get("finished") or fixture.get("finished_provisional"))


def is_live(fixture: dict[str, Any]) -> bool:
    return bool(fixture.get("started")) and not is_finished(fixture)


def current_event_id(game: dict[str, Any], bootstrap: dict[str, Any] | None = None) -> int:
    """Resolve the active Draft GW from ``/api/game``.

    Between gameweeks Draft marks ``current_event_finished`` and supplies
    ``next_event``; in that state the next GW is the useful live/H2H context.
    Bootstrap is only a defensive fallback for older response shapes.
    """
    current = game.get("current_event")
    nxt = game.get("next_event")
    if game.get("current_event_finished") and nxt is not None:
        return int(nxt)
    if current is not None:
        return int(current)
    if nxt is not None:
        return int(nxt)
    events = [row for row in (bootstrap or {}).get("events", []) if isinstance(row, dict)]
    current = next((row for row in events if row.get("is_current")), None)
    if current:
        return int(current["id"])
    finished = [int(row["id"]) for row in events if row.get("finished") and row.get("id") is not None]
    if finished:
        return max(finished)
    nxt = next((row for row in events if row.get("is_next")), None)
    return int(nxt["id"]) if nxt else 1


def player_indexes(bootstrap: dict[str, Any]) -> tuple[dict[int, dict[str, Any]], dict[int, str]]:
    players = {
        int(row["id"]): row
        for row in bootstrap.get("elements", [])
        if isinstance(row, dict) and row.get("id") is not None
    }
    names = {
        player_id: str(row.get("web_name") or row.get("second_name") or row.get("first_name") or player_id)
        for player_id, row in players.items()
    }
    return players, names


def live_index(live_payload: dict[str, Any]) -> dict[int, dict[str, Any]]:
    rows = live_payload.get("elements", [])
    if isinstance(rows, dict):
        result: dict[int, dict[str, Any]] = {}
        for raw_id, row in rows.items():
            if not isinstance(row, dict):
                continue
            element_id = int(row.get("id") if row.get("id") is not None else raw_id)
            result[element_id] = row
        return result
    return {
        int(row["id"]): row
        for row in rows
        if isinstance(row, dict) and row.get("id") is not None
    }


def provisional_bonus_by_element(
    bootstrap: dict[str, Any], live_payload: dict[str, Any], fixtures: list[dict[str, Any]]
) -> dict[int, int]:
    """Calculate provisional 3/2/1 bonus from live BPS for fixtures whose bonus is not confirmed yet.

    Son düdükten sonra da (finished_provisional) resmi bonus gelene kadar geçici bonus sürer.
    """
    in_play = {
        int(row["id"]): row
        for row in fixtures
        if row.get("id") is not None and row.get("started") and not row.get("finished")
    }
    if not in_play:
        return {}
    players, _ = player_indexes(bootstrap)
    by_fixture: dict[int, list[tuple[int, int]]] = defaultdict(list)
    indexed = live_index(live_payload)
    for element_id, row in indexed.items():
        # Sadece sahaya çıkmış oyuncular bonus yarışına girer.
        if int((row.get("stats") or {}).get("minutes") or 0) <= 0:
            continue
        explained = False
        for item in row.get("explain", []) or []:
            if not isinstance(item, dict) or item.get("fixture") is None:
                continue
            fixture_id = int(item["fixture"])
            if fixture_id not in in_play:
                continue
            bps = _stat_from_explain(item, "bps")
            if bps is not None:
                by_fixture[fixture_id].append((element_id, int(bps)))
                explained = True
        if explained:
            continue
        team_id = players.get(element_id, {}).get("team")
        possible = [
            fixture_id
            for fixture_id, fixture in in_play.items()
            if team_id in (fixture.get("team_h"), fixture.get("team_a"))
        ]
        if len(possible) == 1:
            bps = int((row.get("stats") or {}).get("bps") or 0)
            by_fixture[possible[0]].append((element_id, bps))

    awarded: dict[int, int] = defaultdict(int)
    for rows in by_fixture.values():
        groups: dict[int, list[int]] = defaultdict(list)
        for element_id, bps in rows:
            groups[bps].append(element_id)
        places_used = 0
        for bps in sorted(groups, reverse=True):
            if places_used >= 3:
                break
            group = groups[bps]
            # Normal FPL eşitliği (2-3 oyuncu) ödüllendirilir. Çok sayıda oyuncu aynı BPS'te
            # kalmışsa (canlı BPS henüz güncellenmemiş/taban değerde) bu bir sıralama değildir:
            # o gruba ve altına geçici bonus verilmez.
            if places_used + len(group) > 4:
                break
            prize = 3 - places_used
            for element_id in group:
                awarded[element_id] += prize
            places_used += len(group)
    return dict(awarded)


def effective_live_stats(
    bootstrap: dict[str, Any], live_payload: dict[str, Any], fixtures: list[dict[str, Any]]
) -> dict[int, dict[str, int]]:
    """Return minutes, BPS, official/provisional bonus and effective points."""
    players, _ = player_indexes(bootstrap)
    provisional = provisional_bonus_by_element(bootstrap, live_payload, fixtures)
    in_play_teams: set[int] = set()
    for fixture in fixtures:
        if fixture.get("started") and not fixture.get("finished"):
            for key in ("team_h", "team_a"):
                if fixture.get(key) is not None:
                    in_play_teams.add(int(fixture[key]))
    result: dict[int, dict[str, int]] = {}
    for element_id, row in live_index(live_payload).items():
        stats = row.get("stats") or {}
        raw_points = int(stats.get("total_points") or 0)
        official_bonus = int(stats.get("bonus") or 0)
        live_bonus = provisional.get(element_id, official_bonus)
        team_id = players.get(element_id, {}).get("team")
        if team_id in in_play_teams and element_id in provisional:
            points = raw_points - official_bonus + live_bonus
        else:
            points = raw_points
        result[element_id] = {
            "points": points,
            "raw_points": raw_points,
            "minutes": int(stats.get("minutes") or 0),
            "bps": int(stats.get("bps") or 0),
            "bonus": official_bonus,
            "live_bonus": int(live_bonus),
        }
    return result


def player_status(
    element_id: int,
    players: dict[int, dict[str, Any]],
    stats: dict[int, dict[str, int]],
    fixture_state: dict[int, dict[str, Any]],
) -> str:
    """Oyuncunun bu GW'deki canlı durumu (DONE/LIVE/NOT_IN_XI/UPCOMING/NO_SHOW/NO_FIXTURE)."""
    minutes = int(stats.get(element_id, {}).get("minutes", 0) or 0)
    team_id = players.get(element_id, {}).get("team")
    state = fixture_state.get(int(team_id)) if team_id is not None else None
    if not state:
        return NO_FIXTURE
    if state["all_finished"]:
        return DONE if minutes > 0 else NO_SHOW
    if state["any_live"]:
        return LIVE if minutes > 0 else NOT_IN_XI
    if minutes > 0:  # çift maç: ilk maç bitti, ikincisi başlamadı
        return UPCOMING if state["any_upcoming"] else DONE
    return UPCOMING if state["any_upcoming"] else NO_SHOW


def player_statuses(
    bootstrap: dict[str, Any], live_payload: dict[str, Any], fixtures: list[dict[str, Any]]
) -> dict[int, str]:
    """Saha görünümü için tüm oyuncuların durumu."""
    players, _ = player_indexes(bootstrap)
    stats = effective_live_stats(bootstrap, live_payload, fixtures)
    state = _team_fixture_state(fixtures)
    return {element_id: player_status(element_id, players, stats, state) for element_id in players}


def calculate_team_live_score(
    picks_payload: dict[str, Any],
    bootstrap: dict[str, Any],
    live_payload: dict[str, Any],
    fixtures: list[dict[str, Any]],
) -> TeamLiveScore:
    picks = [row for row in picks_payload.get("picks", []) if isinstance(row, dict)]
    picks.sort(key=lambda row: int(row.get("position") or 99))
    players, names = player_indexes(bootstrap)
    stats = effective_live_stats(bootstrap, live_payload, fixtures)
    fixture_state = _team_fixture_state(fixtures)

    def status(element_id: int) -> str:
        return player_status(element_id, players, stats, fixture_state)

    confirmed = _run_autosubs(picks, players, names, stats, status, projected=False)
    projected = _run_autosubs(picks, players, names, stats, status, projected=True)
    starters, used_bench, auto_out, substitutions = projected

    starter_ids = [int(row.get("element") or 0) for row in starters]
    points = sum(stats.get(element_id, {}).get("points", 0) for element_id in starter_ids)
    confirmed_points = sum(
        stats.get(int(row.get("element") or 0), {}).get("points", 0) for row in confirmed[0]
    )
    bench = [row for row in picks if int(row.get("position") or 99) > 11]
    bench_points = sum(
        stats.get(int(row.get("element") or 0), {}).get("points", 0)
        for row in bench
        if int(row.get("element") or 0) not in used_bench
    )
    provisional_count = sum(
        1 for element_id in starter_ids
        if stats.get(element_id, {}).get("live_bonus", 0) > stats.get(element_id, {}).get("bonus", 0)
    )
    tentative = (set(used_bench) - set(confirmed[1])) | (set(auto_out) - set(confirmed[2]))

    counts = Counter(status(element_id) for element_id in starter_ids)
    return TeamLiveScore(
        int(points),
        int(bench_points),
        tuple(substitutions),
        provisional_count,
        tuple(sorted(used_bench)),
        tuple(sorted(auto_out)),
        confirmed_points=int(confirmed_points),
        projected_subs=tuple(sorted(tentative)),
        played=counts[DONE],
        playing=counts[LIVE],
        to_play=counts[UPCOMING],
        not_playing=counts[NOT_IN_XI] + counts[NO_SHOW] + counts[NO_FIXTURE],
    )


def _run_autosubs(picks, players, names, stats, status, projected: bool):
    """FPL auto-sub sırası: ilk 11'de sırayla, yedek sırasına göre, diziliş kuralıyla.

    projected=False: sadece kesin (maçı bitmiş/maçı yok) oynamayanlar çıkar,
                     sadece dakika almış yedek girer.
    projected=True:  maçı başlamış ama dakika almamış oyuncu da çıkar;
                     maçı henüz başlamamış yedek de girebilir (oynayacağı varsayılır).
    """
    starters = [dict(row) for row in picks if int(row.get("position") or 99) <= 11]
    bench = [dict(row) for row in picks if int(row.get("position") or 99) > 11]
    used_bench: set[int] = set()
    auto_subbed_out: set[int] = set()
    substitutions: list[str] = []
    out_states = {NO_SHOW, NO_FIXTURE} | ({NOT_IN_XI} if projected else set())
    in_states = {DONE, LIVE} | ({UPCOMING} if projected else set())

    def element_type(row: dict[str, Any]) -> int:
        return int(players.get(int(row.get("element") or 0), {}).get("element_type") or 0)

    for outgoing in list(starters):
        outgoing_id = int(outgoing.get("element") or 0)
        if status(outgoing_id) not in out_states:
            continue
        outgoing_type = element_type(outgoing)
        candidates = [row for row in bench if int(row.get("element") or 0) not in used_bench]
        if outgoing_type == 1:
            candidates = [row for row in candidates if element_type(row) == 1]
        else:
            candidates = [row for row in candidates if element_type(row) != 1]
        replacement: dict[str, Any] | None = None
        for candidate in candidates:
            candidate_id = int(candidate.get("element") or 0)
            if status(candidate_id) not in in_states:
                continue
            if _legal_after_swap(starters, outgoing, candidate, players):
                replacement = candidate
                break
        if replacement:
            replacement_id = int(replacement["element"])
            starters[starters.index(outgoing)] = replacement
            used_bench.add(replacement_id)
            auto_subbed_out.add(outgoing_id)
            tag = " (tahmini)" if status(outgoing_id) == NOT_IN_XI or status(replacement_id) == UPCOMING else ""
            substitutions.append(f"{names.get(outgoing_id, outgoing_id)} → {names.get(replacement_id, replacement_id)}{tag}")
        elif status(outgoing_id) in {NO_SHOW, NO_FIXTURE}:
            substitutions.append(f"{names.get(outgoing_id, outgoing_id)} için uygun yedek yok")
    return starters, used_bench, auto_subbed_out, substitutions


def _stat_from_explain(item: dict[str, Any], identifier: str) -> int | None:
    for row in item.get("stats", []) or []:
        if isinstance(row, dict) and (row.get("identifier") or row.get("stat")) == identifier:
            return int(row.get("value") or 0)
    return None


def _team_fixture_state(fixtures: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    rows: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for fixture in fixtures:
        for key in ("team_h", "team_a"):
            if fixture.get(key) is not None:
                rows[int(fixture[key])].append(fixture)
    return {
        team_id: {
            "all_finished": bool(team_fixtures) and all(is_finished(row) for row in team_fixtures),
            "any_started": any(bool(row.get("started")) for row in team_fixtures),
            "any_live": any(is_live(row) for row in team_fixtures),
            "any_upcoming": any(not bool(row.get("started")) for row in team_fixtures),
            "live_minute": max((int(row.get("minutes") or 0) for row in team_fixtures if is_live(row)), default=0),
        }
        for team_id, team_fixtures in rows.items()
    }


def _legal_after_swap(
    starters: list[dict[str, Any]],
    outgoing: dict[str, Any],
    candidate: dict[str, Any],
    players: dict[int, dict[str, Any]],
) -> bool:
    types = Counter(
        int(players.get(int(row.get("element") or 0), {}).get("element_type") or 0)
        for row in starters
        if row is not outgoing
    )
    candidate_type = int(players.get(int(candidate.get("element") or 0), {}).get("element_type") or 0)
    types[candidate_type] += 1
    return all(types[pos] >= minimum for pos, minimum in MIN_FORMATION.items()) and all(
        types[pos] <= maximum for pos, maximum in MAX_FORMATION.items()
    )
