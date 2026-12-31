"""İstatistik › Oyuncu: mevkiler, boştakiler, oyuncu karşılaştırma, xG sapması — telefona uygun."""
from __future__ import annotations

from typing import Any

import pandas as pd
import plotly.express as px
import streamlit as st

from fpldraft.analysis_view import _scatter, base, players
from fpldraft.api import DraftAPIError
from fpldraft.insights import free_agents, owner_map
from fpldraft.mobile import cards, chart, fmt, list_table, note, section, sorter
from fpldraft.positional import FREE, METRICS, POS_COLOR, POS_TR, percentile_compare, team_position_table
from fpldraft.ui import load_element_status, load_live_bundle

SECTIONS = ["Mevkiler", "Boştaki oyuncular", "Oyuncu karşılaştır", "xG sapması"]
POS_LABELS = {"Kaleci": "GKP", "Defans": "DEF", "Orta saha": "MID", "Forvet": "FWD"}


def _owner_txt(owner: str) -> str:
    return "boşta" if owner == FREE else owner


def _position(C: dict[str, Any]) -> None:
    pos = POS_LABELS[st.segmented_control("Mevki", list(POS_LABELS), default="Defans", key="pp_pos", required=True,
                                          label_visibility="collapsed", width="stretch")]
    B = base(C)
    allp = players(C, B)
    metrics = METRICS[pos]
    df = allp[allp["pos"] == pos].copy()
    owned = df[df["Sahibi"] != FREE]
    if df.empty:
        st.info("Oyuncu verisi yok.")
        return

    # İlk 3 (kadrolardakiler)
    top = owned.sort_values("total_points", ascending=False).head(3)
    cards((f"#{i} · {r['Sahibi']}", r["Oyuncu"], f"{int(r['total_points'])} puan · {r['Kulüp']} · form {fmt(r['form'])}")
          for i, (_, r) in enumerate(top.iterrows(), start=1))

    # Oyuncu listesi
    who = st.segmented_control("Kimler", ["Kadrolarda", "Boşta", "Hepsi"], default="Kadrolarda", key=f"pw_{pos}",
                               required=True, label_visibility="collapsed", width="stretch")
    extra = [("Dakika", "minutes"), ("Form", "form"), ("Puan/90", "pts90")]
    opts = dict(list(dict(metrics).items()) + [(l, f) for l, f in extra if l not in dict(metrics)])
    label, asc = sorter(list(opts), f"ps_{pos}")
    field = opts[label]
    view = df if who == "Hepsi" else (owned if who == "Kadrolarda" else df[(df["Sahibi"] == FREE) & (df["status"] == "a")])
    view = view.copy()
    view["alt"] = view["Kulüp"] + " · " + view["Sahibi"].map(_owner_txt) + " · " + view["minutes"].map(lambda m: f"{int(m)} dk")
    cols = [("Puan", "total_points")] + ([(label[:7], field)] if field != "total_points" else [("Form", "form")])
    list_table(view.sort_values([field, "total_points"], ascending=[asc, False]), "Oyuncu", cols, sort=field, sub="alt",
               me=B["my_name"], me_field="Sahibi", limit=15, key=f"pl_{pos}")
    note("Değerler oyuncunun bütün sezonudur. Yeşil: senin kadrondaki oyuncular.")

    # Takımlara göre bu mevki
    section(f"Takımlara göre · {POS_TR[pos]}")
    tbl = team_position_table(allp, pos, B["team_list"])
    mlabel = st.selectbox("Metrik", [l for l, _ in metrics], key=f"pm_{pos}")
    mfield = dict(metrics)[mlabel]
    fig = px.bar(tbl.sort_values(mfield), x=mfield, y="Takım", orientation="h", text_auto=".3g",
                 color_discrete_sequence=[POS_COLOR[pos]])
    fig.update_layout(xaxis_title=mlabel, yaxis_title="")
    chart(fig, height=60 + 30 * len(tbl), legend=False)

    if pos != "GKP":
        with st.expander("Performans haritası"):
            _scatter(df, pos, B)


def _free(C: dict[str, Any]) -> None:
    try:
        owners = owner_map(load_element_status(C["league_id"])) or None
    except DraftAPIError:
        owners = None
    try:
        fallback = load_live_bundle(C["league_id"], C["event"], C["entry_pairs"]).get("owned", [])
    except DraftAPIError:
        fallback = []
    fa = free_agents(C["bootstrap"] or {}, owners, fallback)
    if fa.empty:
        st.info("Boşta oyuncu bulunamadı.")
        return
    pos = st.segmented_control("Mevki", ["Hepsi", "GK", "DEF", "MID", "FWD"], default="Hepsi", key="pf_pos",
                               required=True, label_visibility="collapsed", width="stretch")
    label, asc = sorter(["Form", "Toplam puan", "Maç başı", "Son GW", "Dakika"], "pf")
    only_fit = st.toggle("Sadece oynayabilecek durumda olanlar", value=True, key="pf_fit")
    v = fa if pos == "Hepsi" else fa[fa["Mevki"] == pos]
    if only_fit:
        v = v[v["Durum"] == "Uygun"]
    v = v.copy()
    v["alt"] = v.apply(lambda r: f"{r['Mevki']} · {r['Kulüp']}" + ("" if r["Durum"] == "Uygun" else f" · {r['Durum']}")
                       + (f" · {r['Haber'][:40]}" if r["Haber"] else ""), axis=1)
    cols = [("Form", "Form"), ("Puan", "Toplam puan")] + ([(label[:7], label)] if label not in ("Form", "Toplam puan") else [])
    list_table(v.sort_values([label, "Toplam puan"], ascending=[asc, False]), "Oyuncu", cols, sort=label, sub="alt",
               limit=20, key="pf_list")
    note("Form: FPL'in son 30 gün maç başı ortalaması. Durum ve haber FPL verisinden gelir.")


def _compare(C: dict[str, Any]) -> None:
    B = base(C)
    allp = players(C, B)
    pool = allp[allp["minutes"] > 0].sort_values("total_points", ascending=False)
    if pool.empty:
        st.info("Oyuncu verisi yok.")
        return
    label = {int(r.element): f"{r.Oyuncu} · {r.Kulüp} · {r.pos}" for r in pool.itertuples()}
    pos_of = dict(zip(pool["element"].astype(int), pool["pos"]))
    ids = list(label)
    a = st.selectbox("Oyuncu A", ids, format_func=label.get, key="pc_a")
    same = [e for e in ids if pos_of[e] == pos_of[a] and e != a]
    if not same:
        st.info("Bu mevkide karşılaştırılacak başka oyuncu yok.")
        return
    b = st.selectbox("Oyuncu B (aynı mevki)", same, format_func=label.get, key="pc_b")
    comp = percentile_compare(allp, a, b)
    na, nb = label[a].split(" · ")[0], label[b].split(" · ")[0]
    if na == nb:
        nb += " (B)"
    long = comp.melt(id_vars="Metrik", value_vars=["A yüzdelik", "B yüzdelik"], var_name="Oyuncu", value_name="Yüzdelik")
    long["Oyuncu"] = long["Oyuncu"].map({"A yüzdelik": na, "B yüzdelik": nb})
    fig = px.bar(long, x="Yüzdelik", y="Metrik", color="Oyuncu", barmode="group", orientation="h",
                 color_discrete_sequence=["#20a37a", "#e8486f"], range_x=[0, 100])
    fig.update_layout(yaxis={"categoryorder": "array", "categoryarray": list(comp["Metrik"])[::-1], "title": ""})
    chart(fig, height=60 + 34 * len(comp))
    t = comp.copy()
    list_table(t, "Metrik", [(na[:9], "A"), (nb[:9], "B")], rank=False)
    note("Yüzdelik: aynı mevkide en az 270 dk oynamış oyuncular içinde 90 dk başı değerin sırası (100 = en iyi).")


def _xg(C: dict[str, Any]) -> None:
    B = base(C)
    allp = players(C, B)
    att = allp[(allp["pos"].isin(["MID", "FWD", "DEF"])) & (allp["minutes"] >= 270)].copy()
    who = st.segmented_control("Kimler", ["Hepsi", "Boşta", "Kadrolarda"], default="Hepsi", key="px_who",
                               required=True, label_visibility="collapsed", width="stretch")
    if who == "Boşta":
        att = att[att["Sahibi"] == FREE]
    elif who == "Kadrolarda":
        att = att[att["Sahibi"] != FREE]
    att["alt"] = att["pos"] + " · " + att["Kulüp"] + " · " + att["Sahibi"].map(_owner_txt)
    cols = [("G+A", "G+A"), ("xGI", "xgi"), ("Fark", "G+A − xGI")]
    section("Beklentinin altında · yükseliş adayı")
    list_table(att.sort_values("G+A − xGI").head(10), "Oyuncu", cols, sort="G+A − xGI", sub="alt",
               me=B["my_name"], me_field="Sahibi")
    section("Beklentinin üstünde · düşüş riski")
    list_table(att.sort_values("G+A − xGI", ascending=False).head(10), "Oyuncu", cols, sort="G+A − xGI", sub="alt",
               me=B["my_name"], me_field="Sahibi")
    note("Fark = gerçek gol+asist − beklenen (xGI). Büyük eksi: şanssız ama tehlikeli (waiver için değerli). "
         "Büyük artı: çoğu zaman sürdürülemez.")


def render_player(C: dict[str, Any]) -> None:
    sec = st.selectbox("Bölüm", SECTIONS, key="ps_sec", label_visibility="collapsed")
    {"Mevkiler": _position, "Boştaki oyuncular": _free, "Oyuncu karşılaştır": _compare, "xG sapması": _xg}[sec](C)
