"""Tahmin motoru: kulüp gücü, fikstür kolaylığı, oyuncu xP, takım xP,
H2H kazanma olasılığı ve Monte Carlo sezon simülasyonu.

Saf hesaplama modülüdür; API çağrısı yapmaz.
"""
from __future__ import annotations

import math
from collections import defaultdict
from typing import Any

import numpy as np
import pandas as pd

POS = {1: "GK", 2: "DEF", 3: "MID", 4: "FWD"}
FORMATION_LIMITS = {1: (1, 1), 2: (3, 5), 3: (2, 5), 4: (1, 3)}
HOME_ADV = 1.10
PRIOR_GAMES = 5.0  # kulüp gücünde lig ortalamasına çekme


def _f(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _i(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def club_names(bootstrap: dict[str, Any]) -> dict[int, str]:
    return {
        int(t["id"]): str(t.get("short_name") or t.get("name") or t["id"])
        for t in bootstrap.get("teams", []) or []
        if isinstance(t, dict) and t.get("id") is not None
    }


def normalize_fixtures(raw: Any) -> list[dict[str, Any]]:
    """Klasik /fixtures listesi, Draft 'fixtures' sözlüğü veya event/live listesini tek biçime getirir."""
    rows: list[dict[str, Any]] = []
    if isinstance(raw, dict):
        for value in raw.values():
            rows.extend(normalize_fixtures(value))
        return rows
    for fx in raw or []:
        if not isinstance(fx, dict):
            continue
        h, a, gw = _i(fx.get("team_h")), _i(fx.get("team_a")), _i(fx.get("event"))
        if h is None or a is None:
            continue
        rows.append(
            {
                "id": _i(fx.get("id")),
                "event": gw,
                "team_h": h,
                "team_a": a,
                "team_h_score": _i(fx.get("team_h_score")),
                "team_a_score": _i(fx.get("team_a_score")),
                "finished": bool(fx.get("finished") or fx.get("finished_provisional")),
                "started": bool(fx.get("started")),
            }
        )
    seen, out = set(), []
    for fx in rows:
        key = (fx["event"], fx["team_h"], fx["team_a"])
        if key in seen:
            continue
        seen.add(key)
        out.append(fx)
    return out


def club_strength(fixtures: list[dict[str, Any]], club_ids: list[int]) -> pd.DataFrame:
    """Biten maç skorlarından hücum/savunma endeksi (1.0 = lig ortalaması)."""
    gf: dict[int, float] = defaultdict(float)
    ga: dict[int, float] = defaultdict(float)
    n: dict[int, int] = defaultdict(int)
    total_goals, total_games = 0.0, 0
    for fx in fixtures:
        if not fx["finished"] or fx["team_h_score"] is None or fx["team_a_score"] is None:
            continue
        h, a, hs, as_ = fx["team_h"], fx["team_a"], fx["team_h_score"], fx["team_a_score"]
        gf[h] += hs; ga[h] += as_; n[h] += 1
        gf[a] += as_; ga[a] += hs; n[a] += 1
        total_goals += hs + as_
        total_games += 2
    avg = total_goals / total_games if total_games else 1.35
    rows = []
    for club in club_ids:
        games = n.get(club, 0)
        att = (gf.get(club, 0.0) + PRIOR_GAMES * avg) / ((games + PRIOR_GAMES) * avg)
        dfn = (ga.get(club, 0.0) + PRIOR_GAMES * avg) / ((games + PRIOR_GAMES) * avg)
        rows.append({"club": club, "games": games, "att": att, "def": dfn, "gf": gf.get(club, 0), "ga": ga.get(club, 0)})
    frame = pd.DataFrame(rows).set_index("club") if rows else pd.DataFrame(columns=["games", "att", "def", "gf", "ga"])
    frame.attrs["avg_goals"] = avg
    frame.attrs["has_scores"] = total_games > 0
    return frame


def fixture_lambdas(fx: dict[str, Any], strength: pd.DataFrame) -> tuple[float, float]:
    avg = strength.attrs.get("avg_goals", 1.35)

    def get(club: int, col: str) -> float:
        return float(strength.loc[club, col]) if club in strength.index else 1.0

    h, a = fx["team_h"], fx["team_a"]
    lam_h = avg * get(h, "att") * get(a, "def") * math.sqrt(HOME_ADV)
    lam_a = avg * get(a, "att") * get(h, "def") / math.sqrt(HOME_ADV)
    return lam_h, lam_a


def club_fixture_table(
    fixtures: list[dict[str, Any]], strength: pd.DataFrame, names: dict[int, str], gws: list[int]
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Fikstür kolaylık tablosu. Dönüş: (görünen metin, kolaylık skoru 1-5)."""
    avg = strength.attrs.get("avg_goals", 1.35)
    text: dict[int, dict[str, str]] = defaultdict(dict)
    ease: dict[int, dict[str, float]] = defaultdict(dict)
    for gw in gws:
        for fx in [f for f in fixtures if f["event"] == gw]:
            lam_h, lam_a = fixture_lambdas(fx, strength)
            for club, opp, own, against, venue in (
                (fx["team_h"], fx["team_a"], lam_h, lam_a, "E"),
                (fx["team_a"], fx["team_h"], lam_a, lam_h, "D"),
            ):
                score = 3 + 1.6 * math.log(max(own, 0.05) / avg) - 1.6 * math.log(max(against, 0.05) / avg)
                score = max(1.0, min(5.0, score))
                col = f"GW{gw}"
                label = f"{names.get(opp, opp)} ({venue})"
                text[club][col] = (text[club][col] + " + " + label) if col in text[club] else label
                ease[club][col] = ease[club].get(col, 0.0) + score
    clubs = sorted(set(names) | set(text))
    cols = [f"GW{g}" for g in gws]
    t = pd.DataFrame([{**{"Kulüp": names.get(c, c)}, **{k: text[c].get(k, "—") for k in cols}} for c in clubs])
    e = pd.DataFrame([{**{"Kulüp": names.get(c, c)}, **{k: ease[c].get(k, 0.0) for k in cols}} for c in clubs])
    if not e.empty:
        e["Ortalama"] = e[cols].replace(0.0, np.nan).mean(axis=1).fillna(0).round(2)
        t["Ortalama"] = e["Ortalama"]
        order = e.sort_values("Ortalama", ascending=False).index
        t, e = t.loc[order].reset_index(drop=True), e.loc[order].reset_index(drop=True)
    return t, e


def player_projections(
    bootstrap: dict[str, Any],
    fixtures: list[dict[str, Any]],
    strength: pd.DataFrame,
    gws: list[int],
) -> pd.DataFrame:
    """Oyuncu × GW beklenen puan (xP) tablosu."""
    names = club_names(bootstrap)
    avg = strength.attrs.get("avg_goals", 1.35)
    avg_cs = math.exp(-avg)
    played: dict[int, int] = defaultdict(int)
    for fx in fixtures:
        if fx["finished"]:
            played[fx["team_h"]] += 1
            played[fx["team_a"]] += 1
    by_club_gw: dict[tuple[int, int], list[tuple[float, float, bool]]] = defaultdict(list)
    for fx in fixtures:
        if fx["event"] not in gws:
            continue
        lam_h, lam_a = fixture_lambdas(fx, strength)
        by_club_gw[(fx["team_h"], fx["event"])].append((lam_h, lam_a, True))
        by_club_gw[(fx["team_a"], fx["event"])].append((lam_a, lam_h, False))

    rows = []
    for el in bootstrap.get("elements", []) or []:
        if not isinstance(el, dict) or el.get("id") is None:
            continue
        pos = _i(el.get("element_type")) or 0
        club = _i(el.get("team")) or 0
        ppg = _f(el.get("points_per_game"))
        form = _f(el.get("form"), ppg)
        base = 0.6 * ppg + 0.4 * form
        team_games = max(1, played.get(club, 0))
        share = min(1.0, _f(el.get("minutes")) / (90.0 * team_games))
        status = str(el.get("status") or "a")
        chance = el.get("chance_of_playing_next_round")
        if chance is not None:
            avail = _f(chance, 100) / 100.0
        elif status in ("i", "s", "u", "n"):
            avail = 0.0
        elif status == "d":
            avail = 0.5
        else:
            avail = 1.0
        play_prob = avail * (0.35 + 0.65 * share) if share > 0 else avail * 0.15
        row = {
            "element": int(el["id"]),
            "Oyuncu": str(el.get("web_name") or el["id"]),
            "Mevki": POS.get(pos, "?"),
            "pos": pos,
            "club": club,
            "Kulüp": names.get(club, ""),
            "Taban": round(base, 2),
            "Oynama %": round(100 * play_prob),
        }
        total = 0.0
        for gw in gws:
            xp = 0.0
            for own, against, _home in by_club_gw.get((club, gw), []):
                att_ratio = own / avg
                cs_ratio = math.exp(-against) / avg_cs if avg_cs else 1.0
                if pos in (1, 2):
                    ratio = 0.65 * cs_ratio + 0.35 * att_ratio
                elif pos == 3:
                    ratio = 0.75 * att_ratio + 0.25 * cs_ratio
                else:
                    ratio = att_ratio
                mult = max(0.55, min(1.7, 0.35 + 0.65 * ratio))
                xp += base * play_prob * mult
            row[f"GW{gw}"] = round(xp, 2)
            total += xp
        row["Toplam xP"] = round(total, 2)
        rows.append(row)
    return pd.DataFrame(rows)


def best_xi(xp_by_element: dict[int, float], pos_by_element: dict[int, int], squad: list[int]) -> tuple[float, list[int]]:
    """Draft diziliş kurallarına uygun en yüksek xP'li ilk 11."""
    pool = sorted(squad, key=lambda e: xp_by_element.get(e, 0.0), reverse=True)
    chosen: list[int] = []
    count: dict[int, int] = defaultdict(int)
    for pos, (mn, _mx) in FORMATION_LIMITS.items():
        for e in [e for e in pool if pos_by_element.get(e) == pos][:mn]:
            chosen.append(e); count[pos] += 1
    for e in pool:
        if len(chosen) >= 11:
            break
        if e in chosen:
            continue
        pos = pos_by_element.get(e)
        if pos not in FORMATION_LIMITS or count[pos] >= FORMATION_LIMITS[pos][1]:
            continue
        chosen.append(e); count[pos] += 1
    return float(sum(xp_by_element.get(e, 0.0) for e in chosen)), chosen


def league_frames(details: dict[str, Any]) -> tuple[dict[int, dict[str, Any]], pd.DataFrame, pd.DataFrame]:
    """(entries, biten maçlar takım-satırı, kalan maçlar)."""
    entries = {}
    for row in details.get("league_entries", []) or []:
        if isinstance(row, dict) and row.get("id") is not None:
            entries[int(row["id"])] = row
    done, todo = [], []
    for m in details.get("matches", []) or []:
        if not isinstance(m, dict):
            continue
        gw, e1, e2 = _i(m.get("event")), _i(m.get("league_entry_1")), _i(m.get("league_entry_2"))
        if None in (gw, e1, e2):
            continue
        if m.get("finished"):
            p1, p2 = _i(m.get("league_entry_1_points")) or 0, _i(m.get("league_entry_2_points")) or 0
            done.append({"GW": gw, "le": e1, "opp": e2, "pf": p1, "pa": p2})
            done.append({"GW": gw, "le": e2, "opp": e1, "pf": p2, "pa": p1})
        else:
            todo.append({"GW": gw, "le1": e1, "le2": e2})
    return (entries, pd.DataFrame(done, columns=["GW", "le", "opp", "pf", "pa"]),
            pd.DataFrame(todo, columns=["GW", "le1", "le2"]))


def entry_label(row: dict[str, Any]) -> str:
    return str(row.get("entry_name") or row.get("name") or row.get("id"))


def team_score_params(done: pd.DataFrame, entries: dict[int, Any]) -> dict[Any, dict[str, float]]:
    """Takım başına sezon ortalaması ve standart sapma (lig ortalamasına çekilmiş)."""
    league_mean = float(done["pf"].mean()) if not done.empty else 45.0
    league_sd = float(done["pf"].std()) if len(done) > 2 else 13.0
    if not np.isfinite(league_sd) or league_sd <= 0:
        league_sd = 13.0
    out: dict[Any, dict[str, float]] = {}
    for le in entries:
        s = done.loc[done["le"] == le, "pf"]
        n = len(s)
        mean = (s.sum() + 3 * league_mean) / (n + 3)
        sd = math.sqrt(((s.var(ddof=1) if n > 2 else league_sd**2) * n + league_sd**2 * 4) / (n + 4))
        out[le] = {"mean": float(mean), "sd": float(max(6.0, sd)), "n": n}
    out["_league"] = {"mean": league_mean, "sd": league_sd}
    return out


def blended_mu(squad_xp: float | None, season_mean: float, gw_distance: int, league_mean: float, xp_scale: float) -> float:
    """Kadro xP'si yakın haftalarda ağır basar, uzaklaştıkça sezon ortalamasına döner."""
    if squad_xp is None:
        return season_mean
    w = 0.65 * math.exp(-max(0, gw_distance) / 8.0)
    return w * squad_xp * xp_scale + (1 - w) * season_mean


def win_probability(mu_a: float, sd_a: float, mu_b: float, sd_b: float) -> tuple[float, float, float]:
    """Normal yaklaşım + tamsayı skor: (A kazanır, beraberlik, B kazanır)."""
    sd = math.sqrt(sd_a**2 + sd_b**2)

    def cdf(x: float) -> float:
        return 0.5 * (1 + math.erf(x / (sd * math.sqrt(2))))

    diff = mu_a - mu_b
    p_draw = cdf(0.5 - diff) - cdf(-0.5 - diff)
    p_b = cdf(-0.5 - diff)
    p_a = 1 - p_b - p_draw
    return p_a, p_draw, p_b


def simulate_season(
    entries: dict[int, Any],
    done: pd.DataFrame,
    todo: pd.DataFrame,
    mu: dict[tuple[int, int], float],
    params: dict[Any, dict[str, float]],
    n_sims: int = 5000,
    seed: int = 1945,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Kalan H2H maçlarını simüle eder. Dönüş: (özet, sıra dağılımı %)."""
    rng = np.random.default_rng(seed)
    ids = list(entries)
    idx = {le: k for k, le in enumerate(ids)}
    n = len(ids)
    pts = np.zeros(n); pf = np.zeros(n)
    for _, r in done.iterrows():
        k = idx.get(int(r["le"]))
        if k is None:
            continue
        pts[k] += 3 if r["pf"] > r["pa"] else (1 if r["pf"] == r["pa"] else 0)
        pf[k] += r["pf"]
    sim_pts = np.tile(pts, (n_sims, 1))
    sim_pf = np.tile(pf, (n_sims, 1))
    for _, m in todo.iterrows():
        a, b, gw = int(m["le1"]), int(m["le2"]), int(m["GW"])
        if a not in idx or b not in idx:
            continue
        ka, kb = idx[a], idx[b]
        sa = np.round(rng.normal(mu.get((a, gw), params[a]["mean"]), params[a]["sd"], n_sims)).clip(0)
        sb = np.round(rng.normal(mu.get((b, gw), params[b]["mean"]), params[b]["sd"], n_sims)).clip(0)
        sim_pf[:, ka] += sa; sim_pf[:, kb] += sb
        sim_pts[:, ka] += np.where(sa > sb, 3, np.where(sa == sb, 1, 0))
        sim_pts[:, kb] += np.where(sb > sa, 3, np.where(sa == sb, 1, 0))
    key = sim_pts * 1e5 + sim_pf + rng.random((n_sims, n)) * 1e-3
    order = np.argsort(-key, axis=1)
    rank = np.empty_like(order)
    rows_ix = np.arange(n_sims)[:, None]
    rank[rows_ix, order] = np.arange(1, n + 1)
    dist = np.stack([(rank == r).mean(axis=0) for r in range(1, n + 1)], axis=1) * 100
    summary = pd.DataFrame(
        {
            "le": ids,
            "Takım": [entry_label(entries[le]) for le in ids],
            "Şu an puan": pts.astype(int),
            "Beklenen final puanı": sim_pts.mean(axis=0).round(1),
            "Beklenen sıra": rank.mean(axis=0).round(2),
            "Şampiyonluk %": dist[:, 0].round(1),
            "İlk 3 %": dist[:, :3].sum(axis=1).round(1),
            "Sonuncu %": dist[:, -1].round(1),
        }
    ).sort_values(["Beklenen sıra"]).reset_index(drop=True)
    dist_df = pd.DataFrame(dist.round(1), columns=[str(r) for r in range(1, n + 1)])
    dist_df.insert(0, "Takım", [entry_label(entries[le]) for le in ids])
    dist_df = dist_df.set_index("Takım").loc[summary["Takım"]].reset_index()
    return summary, dist_df


def backtest(done: pd.DataFrame, entries: dict[int, Any]) -> dict[str, float] | None:
    """Sadece sezon formuna dayalı H2H tahmininin geçmiş isabeti (sızıntısız)."""
    if done.empty:
        return None
    gws = sorted(done["GW"].unique())
    hits, total, brier = 0, 0, 0.0
    for gw in gws[3:]:
        past = done[done["GW"] < gw]
        params = team_score_params(past, entries)
        now = done[(done["GW"] == gw)]
        for _, r in now.iterrows():
            if r["le"] > r["opp"]:
                continue
            pa, _pdw, pb = win_probability(params[r["le"]]["mean"], params[r["le"]]["sd"],
                                           params[r["opp"]]["mean"], params[r["opp"]]["sd"])
            outcome = 1.0 if r["pf"] > r["pa"] else (0.0 if r["pf"] < r["pa"] else 0.5)
            pick = 1.0 if pa >= pb else 0.0
            hits += int(pick == outcome)
            total += 1
            brier += (pa - outcome) ** 2
    if not total:
        return None
    return {"isabet": 100 * hits / total, "maç": total, "brier": brier / total}
