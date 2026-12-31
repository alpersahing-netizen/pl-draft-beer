"""İstatistik › Takım: telefona uygun, sade ve sıralanabilir takım istatistikleri."""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
import plotly.express as px
import streamlit as st

from fpldraft.analysis_view import base, history, players
from fpldraft.analytics import (
    bench_points_from_picks,
    entry_api_id,
    entry_name,
    official_match_points,
    points_trend,
    transfer_efficiency,
)
from fpldraft.api import DraftAPIError
from fpldraft.insights import finished_results, gameweek_awards, rivalry, season_awards
from fpldraft.mobile import cards, chart, fmt, list_table, note, section, sorter, strip_icon
from fpldraft.positional import FREE, POS_COLOR, POS_TR, oddities
from fpldraft.ui import esc, load_comparison_data, load_live_bundle, load_squad_bundle, load_transactions, render_squad

SECTIONS = ["Güç tablosu", "Form", "Haftalık skorlar", "Ödüller", "Rekabet", "Kadrolar", "Kadro gücü", "Kadro verimi", "Karşılaştır"]


# ---------------------------------------------------------------- güncellik
def fresh_context(C: dict[str, Any]) -> dict[str, Any]:
    """Son düdükler çaldıysa bu haftayı Draft'ın resmi kapanışını beklemeden istatistiğe kat.

    Draft, H2H maçını bonuslar onaylanınca (saatler sonra) 'finished' yapar. Bu arada bütün PL maçları
    bitmişse (finished veya finished_provisional) bu haftanın maçları canlı skorla bitmiş sayılır.
    """
    try:
        bundle = load_live_bundle(C["league_id"], C["event"], C["entry_pairs"])
    except DraftAPIError:
        return dict(C, gw_done=False)
    fixtures = [f for f in bundle.get("fixtures") or [] if isinstance(f, dict)]
    gw_done = bool(fixtures) and all(f.get("finished") or f.get("finished_provisional") for f in fixtures)
    if not gw_done:
        return dict(C, gw_done=False)
    scores = bundle.get("scores") or {}
    details = C["details"] or {}
    key = "matches" if "matches" in details else "league_matches"
    patched = []
    for m in details.get(key) or []:
        if isinstance(m, dict) and int(m.get("event") or 0) == int(C["event"]) and not m.get("finished"):
            e1, e2 = m.get("league_entry_1"), m.get("league_entry_2")
            if e1 in scores and e2 in scores:
                m = dict(m, league_entry_1_points=int(scores[e1]), league_entry_2_points=int(scores[e2]),
                         finished=True, started=True)
        patched.append(m)
    return dict(C, details=dict(details, **{key: patched}), gw_done=True)


def _names(C: dict[str, Any]) -> tuple[dict[int, str], str]:
    entries = C["entries"]
    names = {e: entry_name(entries[e]) for e in C["entry_ids"]}
    return names, names.get(C["my_league_entry_id"], "")


# ---------------------------------------------------------------- bölümler
def _power(C: dict[str, Any]) -> None:
    B = base(C)
    s = B["summary"]
    if s.empty:
        st.info("Henüz biten H2H maçı yok.")
        return
    opts = {"Lig puanı": ("Lig puanı", "P"), "Atılan puan": ("PF", "PF"), "Yenen puan": ("PA", "PA"),
            "Maç ortalaması": ("Ort.", "Ort."), "Dalgalanma (σ)": ("σ", "σ"), "All-play %": ("All-play %", "AP%"),
            "Şans": ("Şans", "Şans")}
    label, asc = sorter(list(opts), "tp")
    field, short = opts[label]
    df = s.copy()
    df["alt"] = df["G-B-M"] + " · ort. " + df["Ort."].map(fmt) + " · şans " + df["Şans"].map(lambda v: f"{v:+.1f}")
    cols = [("P", "Lig puanı"), ("PF", "PF")]
    if field not in ("Lig puanı", "PF"):
        cols.append((short, field))
    df = df.sort_values([field, "Lig puanı", "PF"], ascending=[asc, False, False])
    list_table(df, "Takım", cols, sort=field, sub="alt", me=B["my_name"])
    note("All-play: her hafta herkesle oynasaydın kazanma oranın. Şans = gerçek galibiyet − all-play beklentisi "
         "(+ ise fikstür lehine işlemiş). σ: haftalık skor dalgalanması.")
    section("Öne çıkanlar")
    cards((c["Başlık"], c["Takım"], c["Detay"]) for c in oddities(s, None))


def _form(C: dict[str, Any]) -> None:
    res = finished_results(C["details"])
    if res.empty:
        st.info("Henüz biten H2H maçı yok.")
        return
    _, my = _names(C)
    rows = []
    for _, fr in res.sort_values("GW").groupby("entry_id"):
        last = fr.tail(5)
        kind, streak = fr["Sonuç"].iloc[-1], 0
        for v in reversed(fr["Sonuç"].tolist()):
            if v != kind:
                break
            streak += 1
        rows.append({
            "Takım": fr["Takım"].iloc[0],
            "chips": "".join(f'<span class="chip {v}">{v}</span>' for v in last["Sonuç"]),
            "Form": int((last["Sonuç"] == "G").sum() * 3 + (last["Sonuç"] == "B").sum()),
            "Son5": round(float(last["Puan"].mean()), 1),
            "Sezon": round(float(fr["Puan"].mean()), 1),
            "alt": f"seri {streak}{kind} · sezon ort. {fmt(fr['Puan'].mean())}",
        })
    df = pd.DataFrame(rows)
    opts = {"Form puanı (son 5)": "Form", "Ort. puan (son 5)": "Son5", "Sezon ortalaması": "Sezon"}
    label, asc = sorter(list(opts), "tf")
    field = opts[label]
    df = df.sort_values([field, "Sezon"], ascending=[asc, False])
    list_table(df, "Takım", [("Son 5", "chips"), ("Form", "Form"), ("Ort.", "Son5")], sort=field, sub="alt", me=my,
               extra_html={"chips": lambda r: r["chips"]})
    note("Son 5 maç soldan sağa eskiden yeniye. Form puanı: G=3, B=1.")
    cum = res.sort_values("GW").copy()
    cum["Lig puanı"] = cum["Sonuç"].map({"G": 3, "B": 1, "M": 0})
    cum["Toplam"] = cum.groupby("entry_id")["Lig puanı"].cumsum()
    fig = px.line(cum, x="GW", y="Toplam", color="Takım", markers=False, title="Sezon yarışı (lig puanı)")
    chart(fig, height=380)


def _weekly(C: dict[str, Any]) -> None:
    res = finished_results(C["details"])
    if res.empty:
        st.info("Henüz biten H2H maçı yok.")
        return
    names, my = _names(C)
    mode = st.segmented_control("Görünüm", ["Takıma göre", "Haftaya göre"], default="Takıma göre", key="tw_mode",
                                required=True, label_visibility="collapsed", width="stretch")
    avg = res.groupby("GW")["Puan"].mean()
    if mode == "Takıma göre":
        teams = sorted(res["Takım"].unique())
        team = st.selectbox("Takım", teams, index=teams.index(my) if my in teams else 0, key="tw_team")
        fr = res[res["Takım"] == team].sort_values("GW")
        colors = fr["Sonuç"].map({"G": "#00a86b", "B": "#c9a227", "M": "#e11d48"})
        fig = px.bar(fr, x="GW", y="Puan", title=f"{team} · haftalık skor")
        fig.update_traces(marker_color=list(colors), hovertemplate="GW%{x}: %{y}<extra></extra>")
        fig.add_scatter(x=avg.index, y=avg.values, mode="lines", name="Lig ort.", line=dict(color="#8a93a0", dash="dot"))
        chart(fig, height=300)
        cards([
            ("Ortalama", fmt(fr["Puan"].mean()), f"lig ort. {fmt(avg.mean())}"),
            ("En iyi hafta", f"{int(fr['Puan'].max())}", f"GW{int(fr.loc[fr['Puan'].idxmax(), 'GW'])}"),
            ("En kötü hafta", f"{int(fr['Puan'].min())}", f"GW{int(fr.loc[fr['Puan'].idxmin(), 'GW'])}"),
            ("Ort. üstü hafta", f"{int((fr.set_index('GW')['Puan'] > avg.reindex(fr['GW']).values).sum())}/{len(fr)}", ""),
        ])
        note("Yeşil galibiyet, sarı beraberlik, kırmızı yenilgi. Noktalı çizgi lig ortalaması.")
    else:
        gws = sorted(res["GW"].unique().tolist())
        gw = st.selectbox("Hafta", gws, index=len(gws) - 1, format_func=lambda g: f"GW {g}", key="tw_gw")
        fr = res[res["GW"] == gw].copy()
        fr["alt"] = fr.apply(lambda r: f"{'G' if r['Sonuç'] == 'G' else ('B' if r['Sonuç'] == 'B' else 'M')} · {r['Puan']}-{r['Rakip puan']} vs {r['Rakip']}", axis=1)
        list_table(fr.sort_values("Puan", ascending=False), "Takım", [("Puan", "Puan")], sort="Puan", sub="alt", me=my)
        note(f"GW {gw} lig ortalaması {fmt(fr['Puan'].mean())}.")


def _awards(C: dict[str, Any]) -> None:
    season = season_awards(C["details"])
    if not season:
        st.info("Henüz biten H2H maçı yok.")
        return
    section("Sezon rekorları")
    cards((strip_icon(a["Ödül"]), a["Takım"], a["Detay"]) for a in season)
    gws = sorted(finished_results(C["details"])["GW"].unique().tolist())
    gw = st.selectbox("Haftanın ödülleri", gws, index=len(gws) - 1, format_func=lambda g: f"GW {g}", key="ta_gw")
    cards((strip_icon(a["Ödül"]), a["Takım"], a["Detay"]) for a in gameweek_awards(C["details"], gw))


def _rivalry(C: dict[str, Any]) -> None:
    ids = list(C["entry_ids"])
    if len(ids) < 2:
        st.info("Rekabet için en az iki takım gerekir.")
        return
    entries, my_le = C["entries"], C["my_league_entry_id"]
    a = st.selectbox("Takım", ids, index=ids.index(my_le) if my_le in ids else 0,
                     format_func=lambda e: entry_name(entries[e]), key="tr_a")
    b = st.selectbox("Rakip", [e for e in ids if e != a], format_func=lambda e: entry_name(entries[e]), key="tr_b")
    hist, s = rivalry(C["details"], a, b)
    na, nb = entry_name(entries[a]), entry_name(entries[b])
    cards([(f"{na} galibiyet", s["G"], ""), ("Beraberlik", s["B"], ""), (f"{nb} galibiyet", s["M"], ""),
           ("Toplam skor", f"{s['Atılan']}–{s['Yenen']}", "")])
    if hist.empty:
        note("Bu sezon aralarında biten maç yok.")
        return
    h = hist.copy()
    h["Maç"] = h["GW"].map(lambda g: f"GW {g}")
    h["Skor"] = h["Skor A"].astype(str) + " – " + h["Skor B"].astype(str)
    list_table(h, "Maç", [("Skor", "Skor"), ("", "Sonuç")], rank=False,
               extra_html={"Skor": lambda r: esc(r["Skor"]), "Sonuç": lambda r: f'<span class="chip {r["Sonuç"]}">{r["Sonuç"]}</span>'})


def _squads(C: dict[str, Any]) -> None:
    details, entries, event, my_le = C["details"], C["entries"], C["event"], C["my_league_entry_id"]
    gws = sorted({int(m.get("event")) for m in details.get("matches") or [] if isinstance(m, dict) and m.get("event")} | {event})
    gws = [g for g in gws if g <= event]
    gw = st.selectbox("Hafta", gws, index=len(gws) - 1, format_func=lambda g: f"GW {g}", key="tk_gw")
    ids = list(C["entry_ids"])
    team = st.selectbox("Takım", ids, index=ids.index(my_le) if my_le in ids else 0,
                        format_func=lambda e: entry_name(entries[e]), key="tk_team")
    try:
        bundle = load_squad_bundle(((team, entry_api_id(entries[team])),), gw)
    except DraftAPIError as exc:
        st.warning(f"Kadro verisi alınamadı: {exc}")
        return
    recorded = official_match_points(details, gw, team) if gw != event else None
    render_squad(team, entry_name(entries[team]), bundle, recorded, show_title=False)


def _strength(C: dict[str, Any]) -> None:
    B = base(C)
    owned = players(C, B)
    owned = owned[owned["Sahibi"] != FREE]
    if owned.empty:
        st.info("Sahiplik verisi alınamadı.")
        return
    m = owned.groupby("Sahibi").agg(**{
        "Puan": ("total_points", "sum"), "Gol": ("goals_scored", "sum"), "Asist": ("assists", "sum"),
        "xGI": ("xgi", "sum"), "Clean sheet": ("clean_sheets", "sum"), "DefCon": ("defensive_contribution", "sum"),
        "Bonus": ("bonus", "sum"), "Kurtarış": ("saves", "sum"), "Dakika": ("minutes", "sum"), "Form": ("form", "sum"),
    }).round(1).reset_index().rename(columns={"Sahibi": "Takım"})
    label, asc = sorter([c for c in m.columns if c != "Takım"], "ts")
    m["alt"] = m.apply(lambda r: f"{fmt(r['Gol'])} gol · {fmt(r['Asist'])} asist · {fmt(r['Clean sheet'])} CS", axis=1)
    cols = [("Puan", "Puan")] + ([(label, label)] if label != "Puan" else [("xGI", "xGI")])
    list_table(m.sort_values(label, ascending=asc), "Takım", cols, sort=label, sub="alt", me=B["my_name"])
    note("Güncel kadrodaki oyuncuların bu sezonki toplamları (oyuncu başka takımda kazandığı puanlar dahil).")
    pos_pts = owned.pivot_table(index="Sahibi", columns="pos", values="total_points", aggfunc="sum").fillna(0)
    pos_pts = pos_pts.reindex(columns=["GKP", "DEF", "MID", "FWD"]).fillna(0).rename(columns=POS_TR)
    long = pos_pts.reset_index().melt(id_vars="Sahibi", var_name="Mevki", value_name="Puan")
    fig = px.bar(long, x="Puan", y="Sahibi", color="Mevki", orientation="h", title="Puanın mevkilere dağılımı",
                 color_discrete_map={POS_TR[k]: v for k, v in POS_COLOR.items()})
    fig.update_layout(yaxis={"categoryorder": "total ascending", "title": ""})
    chart(fig, height=60 + 34 * len(pos_pts))


def _efficiency(C: dict[str, Any]) -> None:
    B = base(C)
    picks_le, live_by_gw, eff = history(C, B)
    if eff.empty:
        st.info("Kadro geçmişi alınamadı.")
        return
    agg = eff.groupby("Takım").agg(**{"Resmi": ("Resmi", "sum"), "Optimal": ("Optimal XI", "sum"),
                                      "Kaçan": ("Kaçan puan", "sum"), "Yedekte": ("Yedekte kalan", "sum"),
                                      "Auto-sub": ("Auto-sub", "sum")}).reset_index()
    agg["Verim %"] = (100 * agg["Resmi"] / agg["Optimal"].replace(0, np.nan)).round(1)
    agg = agg.sort_values("Verim %", ascending=False).reset_index(drop=True)
    my = B["my_name"]
    mine = agg[agg["Takım"] == my]
    if not mine.empty:
        r = mine.iloc[0]
        cards([("Verimin", f"%{fmt(r['Verim %'])}", f"{list(agg['Takım']).index(my) + 1}. / {len(agg)}"),
               ("Kaçan puan", fmt(r["Kaçan"]), "yanlış ilk 11"), ("Yedekte kalan", fmt(r["Yedekte"]), "girmeyen yedekler"),
               ("Auto-sub", fmt(r["Auto-sub"]), "otomatik değişiklik")])
    label, asc = sorter(["Verim %", "Kaçan", "Yedekte", "Auto-sub", "Resmi", "Optimal"], "te")
    agg["alt"] = agg.apply(lambda r: f"resmi {fmt(r['Resmi'])} · optimal {fmt(r['Optimal'])}", axis=1)
    cols = [("Verim", "Verim %"), ("Kaçan", "Kaçan")] + ([(label, label)] if label not in ("Verim %", "Kaçan") else [])
    list_table(agg.sort_values(label, ascending=asc), "Takım", cols, sort=label, sub="alt", me=my)
    note("Optimal: o haftanın 15 kişilik kadrosundan kurala uygun en yüksek puanlı 11. "
         "Kaçan = optimal − resmi skor. Yedekte = auto-sub ile girmeyen yedeklerin puanı.")
    with st.expander("Haftalık verim grafiği"):
        teams = sorted(eff["Takım"].unique())
        pick = st.multiselect("Takımlar", teams, default=[my] if my in teams else teams[:1], key="te_pick")
        fig = px.line(eff[eff["Takım"].isin(pick)].sort_values("GW"), x="GW", y="Verim %", color="Takım", markers=True)
        chart(fig, height=300)
    with st.expander("Veri denetimi"):
        audit = []
        for (le, gw), payload in picks_le.items():
            pts = {e: p for e, (p, _m) in live_by_gw.get(gw, {}).items()}
            plist = (payload or {}).get("picks", [])
            off = eff[(eff["le"] == le) & (eff["GW"] == gw)]["Resmi"]
            if not plist or not pts or off.empty:
                continue
            subs = (payload or {}).get("subs", []) or []
            xi = {int(p["element"]) for p in plist if int(p.get("position") or 99) <= 11}
            xi = (xi - {int(s["element_out"]) for s in subs if s.get("element_out") is not None}) | \
                 {int(s["element_in"]) for s in subs if s.get("element_in") is not None}
            calc = sum(pts.get(e, 0) for e in xi)
            audit.append({"Takım": B["names"][le], "GW": gw, "Hesaplanan": calc, "Resmi": int(off.iloc[0])})
        ad = pd.DataFrame(audit)
        if ad.empty:
            st.caption("Denetlenecek veri yok.")
        else:
            bad = ad[ad["Hesaplanan"] != ad["Resmi"]].copy()
            st.caption(f"Tutarlı kayıt: {len(ad) - len(bad)}/{len(ad)}. Resmi skorlar canlı puanlardan yeniden hesaplanıp kıyaslanır.")
            if not bad.empty:
                bad["Kayıt"] = bad["Takım"] + " · GW" + bad["GW"].astype(str)
                list_table(bad, "Kayıt", [("Hesap", "Hesaplanan"), ("Resmi", "Resmi")], rank=False)


def _compare(C: dict[str, Any]) -> None:
    entries, event = C["entries"], C["event"]
    names, my = _names(C)
    options = {names[e]: e for e in C["entry_ids"]}
    default = [my] + [n for n in options if n != my][:1]
    chosen = st.multiselect("Takımlar (en fazla 4)", list(options), default=default, max_selections=4, key="tc_teams")
    ids = tuple(options[n] for n in chosen)
    if not ids:
        st.info("En az bir takım seç.")
        return
    if event > 1:
        g0, g1 = st.slider("GW aralığı", 1, event, (max(1, event - 7), event), key="tc_range")
    else:
        g0 = g1 = 1
    gws = tuple(range(g0, g1 + 1))
    try:
        with st.spinner("Veriler hazırlanıyor…"):
            comp = load_comparison_data(tuple((e, entry_api_id(entries[e])) for e in ids), gws)
    except DraftAPIError as exc:
        st.warning(f"Karşılaştırma verisi alınamadı: {exc}")
        comp = {"picks": {}, "event_points": {}}
    try:
        live_scores = load_live_bundle(C["league_id"], event, C["entry_pairs"]).get("scores", {})
    except DraftAPIError:
        live_scores = {}
    trend = points_trend(C["details"], live_scores, event)
    if not trend.empty:
        trend = trend[trend["entry_id"].isin(ids) & trend["GW"].between(g0, g1)]
        chart(px.line(trend, x="GW", y="Puan", color="Takım", markers=True, title="Haftalık puan"), height=320)
    bench = []
    for e in ids:
        for g in gws:
            pk, pts = comp["picks"].get((e, g)), comp["event_points"].get(g)
            if pk is not None and pts is not None:
                bench.append({"Takım": names[e], "Yedekte": bench_points_from_picks(pk, pts)})
    try:
        eff = transfer_efficiency(load_transactions(C["league_id"]), comp["event_points"], entries, window=3)
    except DraftAPIError:
        eff = pd.DataFrame()
    rows = []
    for e in ids:
        t = trend[trend["entry_id"] == e]["Puan"] if not trend.empty else pd.Series(dtype=float)
        b = sum(x["Yedekte"] for x in bench if x["Takım"] == names[e])
        tr = eff[eff["entry_id"] == e] if not eff.empty else pd.DataFrame()
        rows.append({"Takım": names[e], "Ort.": round(float(t.mean()), 1) if len(t) else 0, "Toplam": int(t.sum()) if len(t) else 0,
                     "Yedekte": b, "Transfer": int(tr["Net transfer puanı"].iloc[0]) if not tr.empty else 0,
                     "alt": (f"{int(tr['Değerlendirilen işlem'].iloc[0])} transfer · olumlu %{fmt(tr['Olumlu transfer %'].iloc[0])}" if not tr.empty else "")})
    list_table(pd.DataFrame(rows).sort_values("Toplam", ascending=False), "Takım",
               [("Ort.", "Ort."), ("Yedek", "Yedekte"), ("Transfer", "Transfer")], sort="Ort.", sub="alt", me=my)
    note("Seçili GW aralığında: haftalık ortalama, yedekte kalan toplam puan ve transfer net puanı "
         "(gelen − giden oyuncunun işlemden sonraki 3 GW puanı).")


def render_team(C: dict[str, Any]) -> None:
    sec = st.selectbox("Bölüm", SECTIONS, key="ts_sec", label_visibility="collapsed")
    {
        "Güç tablosu": _power, "Form": _form, "Haftalık skorlar": _weekly, "Ödüller": _awards, "Rekabet": _rivalry,
        "Kadrolar": _squads, "Kadro gücü": _strength, "Kadro verimi": _efficiency, "Karşılaştır": _compare,
    }[sec](C)
