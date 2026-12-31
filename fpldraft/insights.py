"""Lig içgörüleri: şans endeksi (all-play), form, ödüller, rekabet geçmişi,
boştaki oyuncular ve canlı "oynayacak oyuncu" sayısı.

Tüm fonksiyonlar saf dönüşümlerdir; API çağrısı yapmaz.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Iterable

import pandas as pd

from fpldraft.analytics import entry_name, league_entries, match_rows
from fpldraft.scoring import player_indexes

POSITION_NAMES = {1: "GK", 2: "DEF", 3: "MID", 4: "FWD"}
STATUS_NAMES = {"a": "Uygun", "d": "Şüpheli", "i": "Sakat", "s": "Cezalı", "u": "Kadro dışı", "n": "Uygun değil"}


def _int(row: dict[str, Any], *keys: str) -> int | None:
    for key in keys:
        value = row.get(key)
        if value is None or value == "":
            continue
        try:
            return int(value)
        except (TypeError, ValueError):
            continue
    return None


def _float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def finished_results(details: dict[str, Any]) -> pd.DataFrame:
    """Biten maçlar, takım başına bir satır: GW, entry_id, Takım, Puan, Rakip puan, Sonuç."""
    entries = league_entries(details)
    rows: list[dict[str, Any]] = []
    for match in match_rows(details):
        if not bool(match.get("finished")):
            continue
        gw = _int(match, "event", "event_id", "gameweek")
        e1 = _int(match, "league_entry_1", "entry_1", "entry_1_id")
        e2 = _int(match, "league_entry_2", "entry_2", "entry_2_id")
        p1 = _int(match, "league_entry_1_points", "entry_1_points", "points_1")
        p2 = _int(match, "league_entry_2_points", "entry_2_points", "points_2")
        if None in (gw, e1, e2, p1, p2):
            continue
        for me, them, mp, tp in ((e1, e2, p1, p2), (e2, e1, p2, p1)):
            rows.append(
                {
                    "GW": gw,
                    "entry_id": me,
                    "Takım": entry_name(entries.get(me, {"id": me})),
                    "Rakip": entry_name(entries.get(them, {"id": them})),
                    "rakip_id": them,
                    "Puan": mp,
                    "Rakip puan": tp,
                    "Sonuç": "G" if mp > tp else ("B" if mp == tp else "M"),
                }
            )
    return pd.DataFrame(
        rows, columns=["GW", "entry_id", "Takım", "Rakip", "rakip_id", "Puan", "Rakip puan", "Sonuç"]
    )


def luck_table(details: dict[str, Any]) -> pd.DataFrame:
    """All-play kaydı ve şans endeksi.

    Her GW'de takım, ligdeki diğer herkesle oynamış gibi sayılır. Beklenen
    galibiyet = o GW'de geçtiği rakip oranı (beraberlik yarım). Şans = gerçek
    galibiyet (beraberlik yarım) − beklenen galibiyet.
    """
    results = finished_results(details)
    if results.empty:
        return pd.DataFrame()
    stats: dict[int, dict[str, Any]] = defaultdict(lambda: defaultdict(float))
    for gw, frame in results.groupby("GW"):
        scores = frame.set_index("entry_id")["Puan"].to_dict()
        n = len(scores) - 1
        if n <= 0:
            continue
        for entry_id, pts in scores.items():
            beaten = sum(1 for other, op in scores.items() if other != entry_id and pts > op)
            tied = sum(1 for other, op in scores.items() if other != entry_id and pts == op)
            row = stats[entry_id]
            row["ap_w"] += beaten
            row["ap_d"] += tied
            row["ap_l"] += n - beaten - tied
            row["expected"] += (beaten + 0.5 * tied) / n
    out = []
    for entry_id, frame in results.groupby("entry_id"):
        row = stats.get(entry_id, {})
        wins = int((frame["Sonuç"] == "G").sum())
        draws = int((frame["Sonuç"] == "B").sum())
        losses = int((frame["Sonuç"] == "M").sum())
        actual = wins + 0.5 * draws
        expected = float(row.get("expected", 0.0))
        ap_total = row.get("ap_w", 0) + row.get("ap_d", 0) + row.get("ap_l", 0)
        out.append(
            {
                "entry_id": entry_id,
                "Takım": frame["Takım"].iloc[0],
                "Gerçek G-B-M": f"{wins}-{draws}-{losses}",
                "All-play G-B-M": f"{int(row.get('ap_w', 0))}-{int(row.get('ap_d', 0))}-{int(row.get('ap_l', 0))}",
                "All-play %": round(100 * (row.get("ap_w", 0) + 0.5 * row.get("ap_d", 0)) / ap_total, 1) if ap_total else 0.0,
                "Beklenen G": round(expected, 1),
                "Gerçek G": actual,
                "Şans": round(actual - expected, 1),
                "Atılan": int(frame["Puan"].sum()),
                "Yenen": int(frame["Rakip puan"].sum()),
            }
        )
    table = pd.DataFrame(out).sort_values(["Şans"], ascending=False).reset_index(drop=True)
    return table


def form_table(details: dict[str, Any], last: int = 5) -> pd.DataFrame:
    results = finished_results(details)
    if results.empty:
        return pd.DataFrame()
    icons = {"G": "🟢", "B": "🟡", "M": "🔴"}
    rows = []
    for entry_id, frame in results.sort_values("GW").groupby("entry_id"):
        recent = frame.tail(last)
        streak_kind = frame["Sonuç"].iloc[-1]
        streak = 0
        for value in reversed(frame["Sonuç"].tolist()):
            if value != streak_kind:
                break
            streak += 1
        rows.append(
            {
                "Takım": frame["Takım"].iloc[0],
                f"Son {len(recent)}": "".join(icons[v] for v in recent["Sonuç"]),
                "Form puanı": int((recent["Sonuç"] == "G").sum() * 3 + (recent["Sonuç"] == "B").sum()),
                f"Ort. puan (son {len(recent)})": round(float(recent["Puan"].mean()), 1),
                "Sezon ort.": round(float(frame["Puan"].mean()), 1),
                "Seri": f"{streak}{streak_kind}",
            }
        )
    return pd.DataFrame(rows).sort_values(["Form puanı", "Sezon ort."], ascending=False).reset_index(drop=True)


def season_awards(details: dict[str, Any]) -> list[dict[str, str]]:
    """Sezon rekorları: en yüksek/düşük skor, en farklı galibiyet, kıl payı, şanssız yenilgi, seri."""
    results = finished_results(details)
    if results.empty:
        return []
    awards: list[dict[str, str]] = []

    top = results.loc[results["Puan"].idxmax()]
    awards.append({"Ödül": "🚀 Sezonun en yüksek skoru", "Takım": top["Takım"], "Detay": f"GW{top['GW']} · {top['Puan']} puan"})
    low = results.loc[results["Puan"].idxmin()]
    awards.append({"Ödül": "🧊 Sezonun en düşük skoru", "Takım": low["Takım"], "Detay": f"GW{low['GW']} · {low['Puan']} puan"})

    wins = results[results["Sonuç"] == "G"].copy()
    if not wins.empty:
        wins["Fark"] = wins["Puan"] - wins["Rakip puan"]
        big = wins.loc[wins["Fark"].idxmax()]
        awards.append({"Ödül": "💥 En farklı galibiyet", "Takım": big["Takım"], "Detay": f"GW{big['GW']} · {big['Puan']}-{big['Rakip puan']} vs {big['Rakip']}"})
        close = wins.loc[wins["Fark"].idxmin()]
        awards.append({"Ödül": "😅 Kıl payı galibiyet", "Takım": close["Takım"], "Detay": f"GW{close['GW']} · {close['Puan']}-{close['Rakip puan']} vs {close['Rakip']}"})
    losses = results[results["Sonuç"] == "M"]
    if not losses.empty:
        unlucky = losses.loc[losses["Puan"].idxmax()]
        awards.append({"Ödül": "💔 En şanssız yenilgi", "Takım": unlucky["Takım"], "Detay": f"GW{unlucky['GW']} · {unlucky['Puan']} puan alıp kaybetti ({unlucky['Rakip puan']} vs {unlucky['Rakip']})"})
    wins_only = results[results["Sonuç"] == "G"]
    if not wins_only.empty:
        lucky = wins_only.loc[wins_only["Puan"].idxmin()]
        awards.append({"Ödül": "🍀 En şanslı galibiyet", "Takım": lucky["Takım"], "Detay": f"GW{lucky['GW']} · {lucky['Puan']} puanla kazandı ({lucky['Rakip puan']} vs {lucky['Rakip']})"})

    best_streak = ("", 0, 0)
    for _, frame in results.sort_values("GW").groupby("entry_id"):
        run = 0
        for _, row in frame.iterrows():
            run = run + 1 if row["Sonuç"] == "G" else 0
            if run > best_streak[1]:
                best_streak = (row["Takım"], run, int(row["GW"]))
    if best_streak[1] > 0:
        awards.append({"Ödül": "🔥 En uzun galibiyet serisi", "Takım": best_streak[0], "Detay": f"{best_streak[1]} maç (GW{best_streak[2]}'de ulaştı)"})

    weekly_best = results.loc[results.groupby("GW")["Puan"].idxmax()]
    king = weekly_best["Takım"].value_counts()
    awards.append({"Ödül": "👑 En çok haftanın lideri", "Takım": str(king.index[0]), "Detay": f"{int(king.iloc[0])} kez GW'nin en yüksek skoru"})
    weekly_worst = results.loc[results.groupby("GW")["Puan"].idxmin()]
    spoon = weekly_worst["Takım"].value_counts()
    awards.append({"Ödül": "🥄 En çok haftanın sonuncusu", "Takım": str(spoon.index[0]), "Detay": f"{int(spoon.iloc[0])} kez GW'nin en düşük skoru"})
    return awards


def gameweek_awards(details: dict[str, Any], gw: int) -> list[dict[str, str]]:
    results = finished_results(details)
    frame = results[results["GW"] == int(gw)]
    if frame.empty:
        return []
    top = frame.loc[frame["Puan"].idxmax()]
    low = frame.loc[frame["Puan"].idxmin()]
    out = [
        {"Ödül": "🏆 Haftanın takımı", "Takım": top["Takım"], "Detay": f"{top['Puan']} puan"},
        {"Ödül": "🥄 Haftanın sonuncusu", "Takım": low["Takım"], "Detay": f"{low['Puan']} puan"},
    ]
    losses = frame[frame["Sonuç"] == "M"]
    if not losses.empty:
        unlucky = losses.loc[losses["Puan"].idxmax()]
        out.append({"Ödül": "💔 Şanssız yenilgi", "Takım": unlucky["Takım"], "Detay": f"{unlucky['Puan']} puanla kaybetti"})
    out.append({"Ödül": "📊 Lig ortalaması", "Takım": "—", "Detay": f"{frame['Puan'].mean():.1f} puan"})
    return out


def rivalry(details: dict[str, Any], entry_a: int, entry_b: int) -> tuple[pd.DataFrame, dict[str, Any]]:
    results = finished_results(details)
    frame = results[(results["entry_id"] == entry_a) & (results["rakip_id"] == entry_b)].sort_values("GW")
    summary = {
        "G": int((frame["Sonuç"] == "G").sum()),
        "B": int((frame["Sonuç"] == "B").sum()),
        "M": int((frame["Sonuç"] == "M").sum()),
        "Atılan": int(frame["Puan"].sum()),
        "Yenen": int(frame["Rakip puan"].sum()),
    }
    view = frame[["GW", "Puan", "Rakip puan", "Sonuç"]].rename(columns={"Puan": "Skor A", "Rakip puan": "Skor B"})
    return view.reset_index(drop=True), summary


def owner_map(element_status: Any) -> dict[int, Any]:
    """/league/{id}/element-status → {element_id: owner or None}."""
    rows = element_status.get("element_status") if isinstance(element_status, dict) else element_status
    out: dict[int, Any] = {}
    for row in rows or []:
        if isinstance(row, dict) and row.get("element") is not None:
            out[int(row["element"])] = row.get("owner")
    return out


def free_agents(
    bootstrap: dict[str, Any],
    owners: dict[int, Any] | None,
    owned_fallback: Iterable[int] = (),
) -> pd.DataFrame:
    """Hiçbir takımda olmayan oyuncular. owners boşsa owned_fallback kullanılır."""
    players, names = player_indexes(bootstrap)
    clubs = {
        int(t["id"]): str(t.get("short_name") or t.get("name") or t["id"])
        for t in bootstrap.get("teams", [])
        if isinstance(t, dict) and t.get("id") is not None
    }
    owned = {e for e, owner in (owners or {}).items() if owner} if owners else set(owned_fallback)
    rows = []
    for element_id, player in players.items():
        if element_id in owned:
            continue
        status = str(player.get("status") or "a")
        rows.append(
            {
                "Oyuncu": names.get(element_id, str(element_id)),
                "Mevki": POSITION_NAMES.get(int(player.get("element_type") or 0), "?"),
                "Kulüp": clubs.get(int(player.get("team") or 0), ""),
                "Form": round(_float(player.get("form")), 1),
                "Toplam puan": int(_float(player.get("total_points"))),
                "Maç başı": round(_float(player.get("points_per_game")), 1),
                "Son GW": int(_float(player.get("event_points"))),
                "Dakika": int(_float(player.get("minutes"))),
                "Durum": STATUS_NAMES.get(status, status),
                "Haber": str(player.get("news") or ""),
            }
        )
    return pd.DataFrame(rows)


def players_left(
    picks: dict[str, Any],
    bootstrap: dict[str, Any],
    fixtures: list[dict[str, Any]],
    auto_subbed_in: Iterable[int] = (),
    auto_subbed_out: Iterable[int] = (),
) -> dict[str, int]:
    """Son ilk 11'den kaç oyuncu oynuyor / oynayacak / bitirdi."""
    players, _ = player_indexes(bootstrap)
    by_team: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for fixture in fixtures or []:
        for key in ("team_h", "team_a"):
            if fixture.get(key) is not None:
                by_team[int(fixture[key])].append(fixture)
    out_ids, in_ids = set(auto_subbed_out), list(auto_subbed_in)
    xi = [
        int(p["element"])
        for p in picks.get("picks", [])
        if isinstance(p, dict) and p.get("element") is not None and int(p.get("position") or 99) <= 11
    ]
    xi = [e for e in xi if e not in out_ids] + in_ids
    counts = {"playing": 0, "to_play": 0, "done": 0}
    for element_id in xi:
        team_fixtures = by_team.get(int(players.get(element_id, {}).get("team") or 0), [])
        done = lambda f: bool(f.get("finished") or f.get("finished_provisional"))
        if any(f.get("started") and not done(f) for f in team_fixtures):
            counts["playing"] += 1
        elif any(not f.get("started") for f in team_fixtures):
            counts["to_play"] += 1
        else:
            counts["done"] += 1
    return counts