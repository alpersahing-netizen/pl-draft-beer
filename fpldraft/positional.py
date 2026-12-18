"""Mevki bazlı lig analizi (eski GW1-GW5 HTML raporunun canlı API sürümü)
+ kadro verimi (optimal XI), oyuncu karşılaştırma yardımcıları.

Saf hesaplama modülüdür; API çağrısı yapmaz.
"""
from __future__ import annotations

import math
from collections import defaultdict
from typing import Any, Iterable

import numpy as np
import pandas as pd

POS_CODE = {1: "GKP", 2: "DEF", 3: "MID", 4: "FWD"}
POS_TR = {"GKP": "Kaleci", "DEF": "Defans", "MID": "Orta Saha", "FWD": "Forvet"}
POS_COLOR = {"GKP": "#56a8ff", "DEF": "#20dfbe", "MID": "#9b72ff", "FWD": "#ffad57"}
TEAM_COLORS = ["#39d5ff", "#ff3b78", "#9b72ff", "#ffad57", "#f7d56b", "#20dfbe",
               "#ff7f50", "#7dd3fc", "#c084fc", "#84cc16", "#fb7185", "#94a3b8"]
FREE = "🟢 Boşta"

METRICS: dict[str, list[tuple[str, str]]] = {
    "GKP": [("Puan", "total_points"), ("Clean sheet", "clean_sheets"), ("Kurtarış", "saves"),
            ("Yenilen gol", "goals_conceded"), ("Penaltı kurtarış", "penalties_saved"), ("Bonus", "bonus"),
            ("BPS", "bps"), ("xGC", "expected_goals_conceded")],
    "DEF": [("Puan", "total_points"), ("Clean sheet", "clean_sheets"), ("DefCon", "defensive_contribution"),
            ("CBI", "clearances_blocks_interceptions"), ("Top kazanma", "recoveries"), ("Müdahale", "tackles"),
            ("Gol", "goals_scored"), ("Asist", "assists"), ("xGI", "xgi"), ("Bonus", "bonus")],
    "MID": [("Puan", "total_points"), ("Gol", "goals_scored"), ("Asist", "assists"), ("xG", "expected_goals"),
            ("xA", "expected_assists"), ("xGI", "xgi"), ("DefCon", "defensive_contribution"),
            ("Yaratıcılık", "creativity"), ("Tehdit", "threat"), ("ICT", "ict_index")],
    "FWD": [("Puan", "total_points"), ("Gol", "goals_scored"), ("Asist", "assists"), ("xG", "expected_goals"),
            ("xA", "expected_assists"), ("xGI", "xgi"), ("Tehdit", "threat"), ("ICT", "ict_index"),
            ("Bonus", "bonus"), ("Puan/90", "pts90")],
}
NUMERIC_FIELDS = sorted({m for v in METRICS.values() for _, m in v} - {"xgi", "pts90"} | {
    "minutes", "form", "points_per_game", "event_points", "influence", "expected_goal_involvements"})
PER90 = [("Puan", "total_points"), ("Gol", "goals_scored"), ("Asist", "assists"), ("xG", "expected_goals"),
         ("xA", "expected_assists"), ("xGI", "xgi"), ("DefCon", "defensive_contribution"),
         ("Kurtarış", "saves"), ("BPS", "bps"), ("Tehdit", "threat"), ("Yaratıcılık", "creativity")]


def _f(value: Any) -> float:
    try:
        out = float(value)
        return out if math.isfinite(out) else 0.0
    except (TypeError, ValueError):
        return 0.0


def _i(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def league_maps(details: dict[str, Any]) -> tuple[dict[int, str], dict[int, int]]:
    """(league_entry_id → takım adı, league_entry_id → entry_id)."""
    names, api_ids = {}, {}
    for row in details.get("league_entries", []) or []:
        if not isinstance(row, dict) or row.get("id") is None:
            continue
        le = int(row["id"])
        names[le] = str(row.get("entry_name") or row.get("name") or le)
        api_ids[le] = int(row.get("entry_id") or le)
    return names, api_ids


def finished_matches(details: dict[str, Any]) -> pd.DataFrame:
    rows = []
    for m in details.get("matches", []) or []:
        if not isinstance(m, dict) or not m.get("finished"):
            continue
        gw, a, b = _i(m.get("event")), _i(m.get("league_entry_1")), _i(m.get("league_entry_2"))
        pa, pb = _i(m.get("league_entry_1_points")), _i(m.get("league_entry_2_points"))
        if None in (gw, a, b, pa, pb):
            continue
        rows += [{"GW": gw, "le": a, "opp": b, "pf": pa, "pa": pb},
                 {"GW": gw, "le": b, "opp": a, "pf": pb, "pa": pa}]
    return pd.DataFrame(rows, columns=["GW", "le", "opp", "pf", "pa"])


def league_summary(details: dict[str, Any]) -> pd.DataFrame:
    """Puan durumu + ortalama, σ, all-play %, şans."""
    names, _ = league_maps(details)
    fm = finished_matches(details)
    if fm.empty:
        return pd.DataFrame()
    expected: dict[int, float] = defaultdict(float)
    ap_w: dict[int, float] = defaultdict(float)
    ap_n: dict[int, int] = defaultdict(int)
    for _, frame in fm.groupby("GW"):
        scores = frame.set_index("le")["pf"].to_dict()
        n = len(scores) - 1
        if n <= 0:
            continue
        for le, pts in scores.items():
            beat = sum(1 for o, op in scores.items() if o != le and pts > op)
            tie = sum(1 for o, op in scores.items() if o != le and pts == op)
            expected[le] += (beat + 0.5 * tie) / n
            ap_w[le] += beat + 0.5 * tie
            ap_n[le] += n
    rows = []
    for le, frame in fm.sort_values("GW").groupby("le"):
        w = int((frame.pf > frame.pa).sum()); d = int((frame.pf == frame.pa).sum()); l = int((frame.pf < frame.pa).sum())
        scores = frame["pf"].tolist()
        rows.append({
            "le": le, "Takım": names.get(le, str(le)), "G-B-M": f"{w}-{d}-{l}", "Lig puanı": 3 * w + d,
            "PF": int(frame.pf.sum()), "PA": int(frame.pa.sum()), "Ort.": round(float(np.mean(scores)), 1),
            "σ": round(float(np.std(scores, ddof=1)), 1) if len(scores) > 1 else 0.0,
            "All-play %": round(100 * ap_w[le] / ap_n[le], 1) if ap_n[le] else 0.0,
            "Şans": round((w + 0.5 * d) - expected[le], 2), "scores": scores,
            "gws": frame["GW"].tolist(),
        })
    out = pd.DataFrame(rows).sort_values(["Lig puanı", "PF"], ascending=False).reset_index(drop=True)
    out.insert(0, "#", range(1, len(out) + 1))
    out["All-play sırası"] = out["All-play %"].rank(ascending=False, method="min").astype(int)
    out["Sıra farkı"] = out["#"] - out["All-play sırası"]
    return out


def player_frame(bootstrap: dict[str, Any], owner_name: dict[int, str]) -> pd.DataFrame:
    """Tüm oyuncular + sezon istatistikleri + sahibi. owner_name: element → takım adı."""
    clubs = {int(t["id"]): str(t.get("short_name") or t.get("name") or t["id"])
             for t in bootstrap.get("teams", []) or [] if isinstance(t, dict) and t.get("id") is not None}
    rows = []
    for el in bootstrap.get("elements", []) or []:
        if not isinstance(el, dict) or el.get("id") is None:
            continue
        pos = POS_CODE.get(_i(el.get("element_type")) or 0)
        if pos is None:
            continue
        row: dict[str, Any] = {"element": int(el["id"]), "Oyuncu": str(el.get("web_name") or el["id"]), "pos": pos,
                               "Kulüp": clubs.get(_i(el.get("team")) or 0, ""), "status": str(el.get("status") or "a"),
                               "Haber": str(el.get("news") or "")}
        for field in NUMERIC_FIELDS:
            row[field] = _f(el.get(field))
        xgi = _f(el.get("expected_goal_involvements")) or (row["expected_goals"] + row["expected_assists"])
        row["xgi"] = round(xgi, 2)
        mins = row["minutes"]
        row["pts90"] = round(row["total_points"] * 90 / mins, 2) if mins >= 90 else 0.0
        row["G+A"] = row["goals_scored"] + row["assists"]
        row["G+A − xGI"] = round(row["G+A"] - xgi, 2)
        row["Sahibi"] = owner_name.get(int(el["id"]), FREE)
        rows.append(row)
    return pd.DataFrame(rows)


def team_position_table(players: pd.DataFrame, pos: str, teams: list[str]) -> pd.DataFrame:
    """Her lig takımının o mevkideki oyuncularının toplamı."""
    sub = players[(players["pos"] == pos) & (players["Sahibi"] != FREE)]
    fields = [m for _, m in METRICS[pos]]
    agg = sub.groupby("Sahibi")[list(dict.fromkeys(fields + ["minutes"]))].sum()
    agg["Oyuncu sayısı"] = sub.groupby("Sahibi").size()
    agg = agg.reindex(teams).fillna(0)
    if "pts90" in fields:
        agg["pts90"] = (agg["total_points"] * 90 / agg["minutes"].replace(0, np.nan)).fillna(0).round(2)
    agg.index.name = "Takım"
    return agg.reset_index()


def def_scores(df: pd.DataFrame, pos: str) -> pd.Series:
    """DEF: %60 DefCon + %40 clean sheet (normalize). MID: normalize DefCon. 0-100."""
    dc_max = max(float(df["defensive_contribution"].max()), 1.0)
    if pos == "DEF":
        cs_max = max(float(df["clean_sheets"].max()), 1.0)
        return 100 * (0.6 * df["defensive_contribution"] / dc_max + 0.4 * df["clean_sheets"] / cs_max)
    return 100 * df["defensive_contribution"] / dc_max


def oddities(summary: pd.DataFrame, autosubs: dict[str, int] | None = None) -> list[dict[str, str]]:
    """'İlginç istatistikler ve uç değerler' kartları."""
    if summary.empty:
        return []
    s = summary

    def top(col: str, asc: bool = False) -> pd.Series:
        return s.sort_values(col, ascending=asc).iloc[0]

    weeks = [(r["Takım"], gw, v) for _, r in s.iterrows() for gw, v in zip(r["gws"], r["scores"])]
    hi = max(weeks, key=lambda x: x[2]); lo = min(weeks, key=lambda x: x[2])
    trend = []
    for _, r in s.iterrows():
        sc = r["scores"]
        k = min(3, len(sc) // 2) or 1
        trend.append((r["Takım"], float(np.mean(sc[-k:]) - np.mean(sc[:k]))))
    up = max(trend, key=lambda x: x[1]); down = min(trend, key=lambda x: x[1])
    gap = s.iloc[int(s["Sıra farkı"].abs().argmax())]
    cards = [
        ("🔥", "En yüksek toplam puan", top("PF"), lambda r: f"{r['PF']} puan", "#ff6178"),
        ("🧊", "En düşük toplam puan", top("PF", True), lambda r: f"{r['PF']} puan", "#56a8ff"),
        ("🧱", "En sert fikstür (en çok yenen)", top("PA"), lambda r: f"{r['PA']} PA", "#ffad57"),
        ("🛋️", "En rahat fikstür", top("PA", True), lambda r: f"{r['PA']} PA", "#20dfbe"),
        ("🎢", "En dalgalı skor", top("σ"), lambda r: f"σ {r['σ']}", "#9b72ff"),
        ("🎯", "En istikrarlı skor", top("σ", True), lambda r: f"σ {r['σ']}", "#20dfbe"),
        ("🍀", "En şanslı", top("Şans"), lambda r: f"Şans {r['Şans']:+.2f}", "#f7d56b"),
        ("🌧️", "En şanssız", top("Şans", True), lambda r: f"Şans {r['Şans']:+.2f}", "#56a8ff"),
        ("👑", "All-play lideri", top("All-play %"), lambda r: f"%{r['All-play %']}", "#f7d56b"),
    ]
    out = [{"icon": i, "Başlık": t, "Takım": r["Takım"], "Detay": f(r), "renk": c} for i, t, r, f, c in cards]
    out += [
        {"icon": "🚀", "Başlık": "Tek haftalık rekor", "Takım": hi[0], "Detay": f"GW{hi[1]}: {hi[2]}", "renk": "#ff6178"},
        {"icon": "🕳️", "Başlık": "Tek haftalık dip", "Takım": lo[0], "Detay": f"GW{lo[1]}: {lo[2]}", "renk": "#64748b"},
        {"icon": "📈", "Başlık": "En çok yükselen (ilk → son haftalar)", "Takım": up[0], "Detay": f"{up[1]:+.1f} puan", "renk": "#20dfbe"},
        {"icon": "📉", "Başlık": "En çok düşen (ilk → son haftalar)", "Takım": down[0], "Detay": f"{down[1]:+.1f} puan", "renk": "#ff6178"},
        {"icon": "🧭", "Başlık": "Gerçek sıra / all-play sapması", "Takım": gap["Takım"],
         "Detay": f"Gerçek {gap['#']}. · all-play {gap['All-play sırası']}.", "renk": "#ffad57"},
    ]
    if autosubs:
        team, n = max(autosubs.items(), key=lambda x: x[1])
        out.append({"icon": "🔄", "Başlık": "En çok otomatik değişiklik", "Takım": team, "Detay": f"{n} değişiklik", "renk": "#9b72ff"})
    return out


def live_points(live_payload: dict[str, Any]) -> dict[int, tuple[int, int]]:
    """event/{gw}/live → {element: (puan, dakika)}."""
    raw = live_payload.get("elements", {}) if isinstance(live_payload, dict) else {}
    items = raw.items() if isinstance(raw, dict) else [(r.get("id"), r) for r in raw if isinstance(r, dict)]
    out = {}
    for key, row in items:
        if not isinstance(row, dict):
            continue
        stats = row.get("stats") or {}
        if isinstance(stats, list):
            stats = stats[0] if stats and isinstance(stats[0], dict) else {}
        el = _i(row.get("id") if row.get("id") is not None else key)
        if el is not None:
            out[el] = (int(_f(stats.get("total_points"))), int(_f(stats.get("minutes"))))
    return out


def optimal_xi(points: dict[int, int], pos_by: dict[int, int], squad: Iterable[int]) -> tuple[int, list[int]]:
    """Draft kurallarına (1 GK, 3-5 DEF, 2-5 MID, 1-3 FWD) uygun en yüksek puanlı ilk 11."""
    squad = list(squad)
    by_pos = {p: sorted([e for e in squad if pos_by.get(e) == p], key=lambda e: points.get(e, 0), reverse=True)
              for p in (1, 2, 3, 4)}
    if not by_pos[1]:
        return 0, []
    best: tuple[int, list[int]] = (-1, [])
    for d in range(3, 6):
        for m in range(2, 6):
            f = 10 - d - m
            if not 1 <= f <= 3:
                continue
            if len(by_pos[2]) < d or len(by_pos[3]) < m or len(by_pos[4]) < f:
                continue
            xi = by_pos[1][:1] + by_pos[2][:d] + by_pos[3][:m] + by_pos[4][:f]
            total = sum(points.get(e, 0) for e in xi)
            if total > best[0]:
                best = (total, xi)
    return max(best[0], 0), best[1]


def lineup_efficiency(
    details: dict[str, Any],
    picks: dict[tuple[int, int], dict[str, Any] | None],
    live_by_gw: dict[int, dict[int, tuple[int, int]]],
    pos_by: dict[int, int],
) -> pd.DataFrame:
    """Takım × GW: resmi skor, optimal XI, kaçan puan, yedekte kalan, auto-sub sayısı. picks anahtarı: (league_entry_id, gw)."""
    names, _ = league_maps(details)
    fm = finished_matches(details)
    official = {(int(r.le), int(r.GW)): int(r.pf) for r in fm.itertuples()}
    rows = []
    for (le, gw), payload in picks.items():
        pts = {e: p for e, (p, _m) in live_by_gw.get(gw, {}).items()}
        plist = [p for p in (payload or {}).get("picks", []) if isinstance(p, dict) and p.get("element") is not None]
        if not plist or not pts:
            continue
        off = official.get((le, gw))
        if off is None:
            continue
        squad = [int(p["element"]) for p in plist]
        subs = [s for s in (payload or {}).get("subs", []) or [] if isinstance(s, dict)]
        sub_in = {int(s["element_in"]) for s in subs if s.get("element_in") is not None}
        bench = [int(p["element"]) for p in plist if int(p.get("position") or 99) > 11]
        opt, _xi = optimal_xi(pts, pos_by, squad)
        rows.append({"le": le, "Takım": names.get(le, str(le)), "GW": gw, "Resmi": off, "Optimal XI": opt,
                     "Kaçan puan": max(0, opt - off),
                     "Yedekte kalan": sum(pts.get(e, 0) for e in bench if e not in sub_in),
                     "Auto-sub": len(subs), "Verim %": round(100 * off / opt, 1) if opt > 0 else 100.0})
    return pd.DataFrame(rows, columns=["le", "Takım", "GW", "Resmi", "Optimal XI", "Kaçan puan",
                                       "Yedekte kalan", "Auto-sub", "Verim %"])


def percentile_compare(players: pd.DataFrame, a: int, b: int, min_minutes: int = 270) -> pd.DataFrame:
    """İki oyuncuyu aynı mevkideki (≥ min_minutes) oyunculara göre 90 dk başı yüzdelik dilimde kıyaslar."""
    pa = players[players["element"] == a].iloc[0]
    pb = players[players["element"] == b].iloc[0]
    pool = players[(players["pos"] == pa["pos"]) & (players["minutes"] >= min_minutes)]
    rows = []
    for label, field in PER90:
        if pa["pos"] == "GKP" and field in ("goals_scored", "expected_goals", "threat", "defensive_contribution"):
            continue
        if pa["pos"] != "GKP" and field == "saves":
            continue

        def per90(r: pd.Series) -> float:
            return float(r[field]) * 90 / float(r["minutes"]) if r["minutes"] > 0 else 0.0

        dist = (pool[field] * 90 / pool["minutes"]).to_numpy() if not pool.empty else np.array([0.0])
        va, vb = per90(pa), per90(pb)
        rows.append({"Metrik": f"{label}/90", "A": round(va, 2), "B": round(vb, 2),
                     "A yüzdelik": round(100 * float((dist <= va).mean())),
                     "B yüzdelik": round(100 * float((dist <= vb).mean()))})
    return pd.DataFrame(rows)
