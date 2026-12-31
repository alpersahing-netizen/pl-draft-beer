"""Teknik analiz parçaları. Takım sayfası (lig özeti, verim, denetim) ve Oyuncu sayfası
(mevkiler, karşılaştırma, xG sapması) bu fonksiyonları ayrı ayrı çağırır.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from fpldraft.api import DraftAPI, DraftAPIError
from fpldraft.positional import (
    FREE, METRICS, POS_COLOR, POS_TR, TEAM_COLORS,
    def_scores, league_maps, league_summary, lineup_efficiency, live_points,
    oddities, percentile_compare, player_frame, team_position_table,
)
from fpldraft.ui import esc, load_element_status, load_squad_bundle, table

CSS = """<style>
.odd{border:1px solid rgba(127,127,127,.3);border-radius:14px;padding:12px 14px;position:relative;overflow:hidden;min-height:118px}
.odd:after{content:"";position:absolute;width:80px;height:80px;border-radius:50%;right:-26px;top:-26px;background:var(--c);opacity:.18}
.odd .i{font-size:22px}.odd .t{font-size:.68rem;text-transform:uppercase;letter-spacing:.06em;opacity:.7}
.odd .b{font-size:1.05rem;font-weight:800;margin:4px 0 2px}.odd .d{font-size:.78rem;opacity:.8}
.top3{border:1px solid rgba(127,127,127,.3);border-radius:14px;padding:12px 14px;border-top:4px solid var(--c)}
.top3 .m{font-size:1.6rem;font-weight:900;color:var(--c)}.top3 .n{font-size:1.15rem;font-weight:800}
.top3 .s{font-size:.75rem;opacity:.75}
</style>"""


@st.cache_data(ttl=1800, show_spinner=False)
def load_history(entry_ids: tuple[int, ...], gws: tuple[int, ...]) -> tuple[dict, dict]:
    """(picks[(entry_id, gw)], live[gw]). Biten GW'ler değişmediği için uzun önbellek."""
    api = DraftAPI()

    def pick(job: tuple[int, int]):
        try:
            return job, api.get(f"entry/{job[0]}/event/{job[1]}", allow_404=True)
        except DraftAPIError:
            return job, None

    def live(gw: int):
        try:
            return gw, live_points(api.get(f"event/{gw}/live", allow_404=True) or {})
        except DraftAPIError:
            return gw, {}

    with ThreadPoolExecutor(max_workers=8) as pool:
        picks = dict(pool.map(pick, [(e, g) for e in entry_ids for g in gws]))
        lives = dict(pool.map(live, gws))
    return picks, lives


# ---------------------------------------------------------------- hazırlık
def base(C: dict[str, Any]) -> dict[str, Any]:
    st.markdown(CSS, unsafe_allow_html=True)
    details, game = C["details"] or {}, C["game"] or {}
    names, api_ids = league_maps(details)
    team_list = list(names.values())
    current = int(game.get("current_event") or 1)
    # Son düdükler çaldıysa (C["gw_done"]) bu hafta da hesaba girer; Draft'ın resmi kapanışını beklemez.
    finished_gw = current if (game.get("current_event_finished") or C.get("gw_done")) else current - 1
    return {
        "names": names,
        "api_ids": api_ids,
        "team_list": team_list,
        "color_of": {t: TEAM_COLORS[i % len(TEAM_COLORS)] for i, t in enumerate(team_list)} | {FREE: "#f7d56b"},
        "my_name": {api_ids[le]: n for le, n in names.items()}.get(C["team_id"], team_list[0] if team_list else ""),
        "summary": league_summary(details),
        "finished_gw": finished_gw,
        "hist_gws": tuple(range(1, max(finished_gw, 0) + 1)),
    }


def players(C: dict[str, Any], B: dict[str, Any]) -> pd.DataFrame:
    """Tüm oyuncular + sahibi. Sahiplik: element-status; alınamazsa bu GW kadroları."""
    names, api_ids = B["names"], B["api_ids"]
    entry_to_name = {api_ids[le]: n for le, n in names.items()}
    owner_name: dict[int, str] = {}
    try:
        status = load_element_status(C["league_id"])
    except DraftAPIError:
        status = None
    rows = status.get("element_status", []) if isinstance(status, dict) else (status or [])
    for r in rows:
        if isinstance(r, dict) and r.get("element") is not None and r.get("owner"):
            owner_name[int(r["element"])] = entry_to_name.get(int(r["owner"]), names.get(int(r["owner"]), FREE))
    if not owner_name:
        try:
            bundle = load_squad_bundle(C["entry_pairs"], C["event"])
            for le, payload in bundle["picks"].items():
                for p in payload.get("picks", []):
                    owner_name[int(p["element"])] = names.get(le, FREE)
        except DraftAPIError:
            pass
    return player_frame(C["bootstrap"] or {}, owner_name)


def history(C: dict[str, Any], B: dict[str, Any]) -> tuple[dict, dict, pd.DataFrame]:
    hist_gws, api_ids = B["hist_gws"], B["api_ids"]
    with st.spinner(f"{len(hist_gws)} GW'lik kadro ve puan geçmişi alınıyor (ilk açılışta biraz sürebilir)..."):
        picks_raw, live_by_gw = load_history(tuple(api_ids.values()), hist_gws) if hist_gws else ({}, {})
    pos_by = {int(e["id"]): int(e.get("element_type") or 0) for e in (C["bootstrap"] or {}).get("elements", []) if isinstance(e, dict)}
    picks_le = {(le, g): picks_raw.get((eid, g)) for le, eid in api_ids.items() for g in hist_gws}
    eff = lineup_efficiency(C["details"] or {}, picks_le, live_by_gw, pos_by)
    return picks_le, live_by_gw, eff


def _odd_card(col, c: dict[str, str]) -> None:
    col.markdown(f'<div class="odd" style="--c:{c["renk"]}"><div class="i">{esc(c["icon"])}</div>'
                 f'<div class="t">{esc(c["Başlık"])}</div><div class="b">{esc(c["Takım"])}</div>'
                 f'<div class="d">{esc(c["Detay"])}</div></div>', unsafe_allow_html=True)


# ================================================================= TAKIM
def render_league_summary(C: dict[str, Any]) -> None:
    """Güç tablosu (ort., σ, all-play, şans), şans grafiği, haftalık ısı haritası, uç değer kartları,
    kadro gücü (güncel kadroların sezon toplamları)."""
    B = base(C)
    summary = B["summary"]
    if summary.empty:
        st.info("Henüz biten H2H maçı yok.")
        return
    st.subheader("Güç tablosu")
    table(summary[["#", "Takım", "G-B-M", "Lig puanı", "PF", "PA", "Ort.", "σ", "All-play %", "Şans"]], hide_index=True,
          column_config={"σ": st.column_config.NumberColumn("σ", help="Haftalık skorun standart sapması (dalgalanma)"),
                         "All-play %": st.column_config.NumberColumn("All-play %", help="Her hafta herkesle oynasaydı kazanma oranı"),
                         "Şans": st.column_config.NumberColumn("Şans", help="Gerçek galibiyet − all-play beklenen galibiyet")})
    fig = px.bar(summary.sort_values("Şans"), x="Şans", y="Takım", orientation="h", color="Şans",
                 color_continuous_scale="RdYlGn", color_continuous_midpoint=0, title="Şans endeksi")
    fig.update_layout(margin=dict(l=10, r=10, t=50, b=10), coloraxis_showscale=False, height=max(320, 32 * len(summary)), yaxis_title="")
    st.plotly_chart(fig, width="stretch")
    st.caption("All-play: her GW'de takımın ligdeki herkesle oynadığı varsayılır. Şans pozitifse fikstür lehine işlemiş, "
               "negatifse iyi oynayıp kaybetmiş demektir.")

    st.subheader("Haftalık skor ısı haritası")
    heat = pd.DataFrame({r["Takım"]: dict(zip([f"GW{g}" for g in r["gws"]], r["scores"])) for _, r in summary.iterrows()}).T
    heat = heat[sorted(heat.columns, key=lambda c: int(c[2:]))]
    fig = px.imshow(heat, text_auto=True, aspect="auto", color_continuous_scale="RdYlGn")
    fig.update_layout(margin=dict(l=10, r=10, t=10, b=10), height=90 + 30 * len(heat), coloraxis_showscale=False)
    st.plotly_chart(fig, width="stretch")

    st.subheader("İlginç istatistikler ve uç değerler")
    cards = oddities(summary, None)
    for i in range(0, len(cards), 4):
        cols = st.columns(4)
        for col, c in zip(cols, cards[i:i + 4]):
            _odd_card(col, c)
        st.write("")


def render_squad_strength(C: dict[str, Any]) -> None:
    """Güncel kadroların sezon toplamları ve puanın mevkilere dağılımı."""
    B = base(C)
    owned = players(C, B)
    owned = owned[owned["Sahibi"] != FREE]
    if owned.empty:
        st.info("Sahiplik verisi alınamadı.")
        return
    st.subheader("Kadro gücü (güncel kadro, sezon toplamı)")
    matrix = owned.groupby("Sahibi").agg(**{
        "Toplam puan": ("total_points", "sum"), "Clean sheet": ("clean_sheets", "sum"),
        "Gol": ("goals_scored", "sum"), "Asist": ("assists", "sum"), "xGI": ("xgi", "sum"),
        "DefCon": ("defensive_contribution", "sum"), "Bonus": ("bonus", "sum"), "BPS": ("bps", "sum"),
        "Kurtarış": ("saves", "sum"), "Dakika": ("minutes", "sum"),
    }).round(1).reset_index().rename(columns={"Sahibi": "Takım"}).sort_values("Toplam puan", ascending=False)
    table(matrix, hide_index=True)
    pos_pts = owned.pivot_table(index="Sahibi", columns="pos", values="total_points", aggfunc="sum").fillna(0)
    pos_pts = pos_pts.reindex(columns=["GKP", "DEF", "MID", "FWD"]).fillna(0).rename(columns=POS_TR)
    fig = px.bar(pos_pts.reset_index().melt(id_vars="Sahibi", var_name="Mevki", value_name="Puan"),
                 x="Puan", y="Sahibi", color="Mevki", orientation="h", title="Kadro puanının mevkilere dağılımı",
                 color_discrete_map={POS_TR[k]: v for k, v in POS_COLOR.items()})
    fig.update_layout(margin=dict(l=10, r=10, t=50, b=10), height=420, yaxis_title="", legend_title_text="",
                      yaxis={"categoryorder": "total ascending"}, legend=dict(orientation="h", y=-0.12))
    st.plotly_chart(fig, width="stretch")
    st.caption("Değerler oyuncuların bütün sezonudur; sahiplik güncel kadroyu yansıtır.")


def render_efficiency(C: dict[str, Any]) -> None:
    """Kadro verimi (optimal XI), auto-sub geçmişi ve veri denetimi."""
    B = base(C)
    picks_le, live_by_gw, eff = history(C, B)
    my_name, names = B["my_name"], B["names"]
    st.subheader("Kadro verimi: resmi skor vs. o haftanın optimal ilk 11'i")
    if eff.empty:
        st.info("Kadro geçmişi alınamadı.")
        return
    agg = eff.groupby("Takım").agg(**{"Resmi": ("Resmi", "sum"), "Optimal XI": ("Optimal XI", "sum"),
                                      "Kaçan puan": ("Kaçan puan", "sum"), "Yedekte kalan": ("Yedekte kalan", "sum"),
                                      "Auto-sub": ("Auto-sub", "sum")}).reset_index()
    agg["Verim %"] = (100 * agg["Resmi"] / agg["Optimal XI"].replace(0, np.nan)).round(1)
    agg = agg.sort_values("Verim %", ascending=False)
    mine = agg[agg["Takım"] == my_name]
    if not mine.empty:
        r = mine.iloc[0]
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Senin verimin", f"%{r['Verim %']}")
        m2.metric("Kaçan puan", int(r["Kaçan puan"]))
        m3.metric("Yedekte kalan", int(r["Yedekte kalan"]))
        m4.metric("Verim sırası", f"{list(agg['Takım']).index(my_name) + 1}/{len(agg)}")
    table(agg, hide_index=True)
    fig = px.bar(agg.sort_values("Kaçan puan"), x="Kaçan puan", y="Takım", orientation="h", color="Verim %",
                 color_continuous_scale="RdYlGn", title="Yanlış ilk 11 yüzünden kaçan puan")
    fig.update_layout(height=420, margin=dict(l=10, r=10, t=50, b=10), yaxis_title="")
    st.plotly_chart(fig, width="stretch")
    fig = px.line(eff.sort_values("GW"), x="GW", y="Verim %", color="Takım", markers=True,
                  color_discrete_map=B["color_of"], title="Haftalık verim %")
    fig.update_layout(height=420, margin=dict(l=10, r=10, t=50, b=10), legend_title_text="", hovermode="x unified")
    st.plotly_chart(fig, width="stretch")
    st.caption("Optimal XI: o haftanın 15 kişilik kadrosundan Draft kurallarına (1 GK, 3-5 DEF, 2-5 MID, 1-3 FWD) "
               "uygun en yüksek puanlı 11. Resmi skor H2H sonucundan alınır (auto-sub dahil). "
               "Yedekte kalan: auto-sub ile girmeyen yedeklerin puanı.")

    st.subheader("Auto-sub geçmişi")
    totals = eff.groupby("Takım")["Auto-sub"].sum().sort_values(ascending=False)
    if totals.sum() > 0:
        st.caption(f"🔄 En çok otomatik değişiklik: **{esc(totals.index[0])}** · {int(totals.iloc[0])} değişiklik")
    table(eff.pivot_table(index="Takım", columns="GW", values="Auto-sub", aggfunc="sum").fillna(0).astype(int))

    st.subheader("Veri denetimi")
    st.caption("Her takım × GW için resmi H2H skoru, kadronun o haftaki canlı puanlarından auto-sub dahil yeniden hesaplanır.")
    audit = []
    for (le, gw), payload in picks_le.items():
        pts = {e: p for e, (p, _m) in live_by_gw.get(gw, {}).items()}
        plist = (payload or {}).get("picks", [])
        if not plist or not pts:
            continue
        subs = (payload or {}).get("subs", []) or []
        xi = {int(p["element"]) for p in plist if int(p.get("position") or 99) <= 11}
        xi = (xi - {int(s["element_out"]) for s in subs if s.get("element_out") is not None}) | \
             {int(s["element_in"]) for s in subs if s.get("element_in") is not None}
        off = eff[(eff["le"] == le) & (eff["GW"] == gw)]["Resmi"]
        if off.empty:
            continue
        calc = sum(pts.get(e, 0) for e in xi)
        audit.append({"Takım": names[le], "GW": gw, "Hesaplanan": calc, "Resmi": int(off.iloc[0]), "Fark": calc - int(off.iloc[0])})
    audit_df = pd.DataFrame(audit)
    if audit_df.empty:
        st.info("Denetlenecek veri yok.")
        return
    ok = int((audit_df["Fark"] == 0).sum())
    st.metric("Tutarlı kayıt", f"{ok}/{len(audit_df)}")
    bad = audit_df[audit_df["Fark"] != 0]
    if bad.empty:
        st.success("Tüm takım × GW skorları canlı puanlarla birebir tutuyor.")
    else:
        st.warning("Uyuşmayan kayıtlar (genelde sonradan düzeltilen bonus/istatistiklerden kaynaklanır):")
        table(bad.sort_values(["GW", "Takım"]), hide_index=True, max_rows=10, key="audit_all")


# ================================================================= OYUNCU
def _scatter(df: pd.DataFrame, pos: str, B: dict[str, Any]) -> None:
    team_list = B["team_list"]
    shown = st.multiselect("Haritada gösterilecek takımlar", team_list + [FREE], default=team_list + [FREE], key=f"sc_{pos}")
    base_df = df[df["minutes"] > 0].copy()
    if base_df.empty:
        return
    if pos == "FWD":
        x, y = "xgi", "G+A"
        title, xl, yl = "Beklenen ve gerçekleşen gol katkısı", "xGI (xG + xA) →", "Gol + asist →"
    else:
        base_df["Defans skoru"] = def_scores(base_df, pos).round(1)
        x, y = "Defans skoru", "xgi"
        title = "Defansif ve ofansif performans haritası"
        xl = "Defansif bileşik skor (%60 DefCon + %40 CS) →" if pos == "DEF" else "Normalize DefCon →"
        yl = "xGI (xG + xA) →"
    if not shown:
        st.info("En az bir takım seç.")
        return
    view = base_df[base_df["Sahibi"].isin(shown)]
    fig = px.scatter(view, x=x, y=y, color="Sahibi", color_discrete_map=B["color_of"], hover_name="Oyuncu",
                     hover_data={"Kulüp": True, "total_points": True, "expected_goals": ":.2f",
                                 "expected_assists": ":.2f", "defensive_contribution": True, "Sahibi": False},
                     title=title)
    fig.update_traces(marker=dict(size=10, line=dict(width=1, color="rgba(255,255,255,.6)")))
    if pos == "FWD":
        m = float(max(base_df[x].max(), base_df[y].max(), 1)) + 0.5
        fig.add_shape(type="line", x0=0, y0=0, x1=m, y1=m, line=dict(dash="dash", color="#9aa7b0"))
        fig.add_annotation(x=m * 0.18, y=m * 0.9, text="BEKLENTİNİN ÜZERİNDE", showarrow=False, font=dict(color="#20dfbe"))
        fig.add_annotation(x=m * 0.85, y=m * 0.1, text="BEKLENTİNİN ALTINDA", showarrow=False, font=dict(color="#ff6178"))
    else:
        xm, ym = float(base_df[x].median()), float(base_df[y].median())
        fig.add_vline(x=xm, line_dash="dash", line_color="#8ea4ba")
        fig.add_hline(y=ym, line_dash="dash", line_color="#8ea4ba")
        fig.add_annotation(x=base_df[x].max(), y=base_df[y].max(), text="İKİ YÖNLÜ ELİT", showarrow=False,
                           xanchor="right", font=dict(color=POS_COLOR[pos]))
        fig.add_annotation(x=0, y=base_df[y].max(), text="OFANSİF AĞIRLIKLI", showarrow=False, xanchor="left", font=dict(color="#ffad57"))
        fig.add_annotation(x=base_df[x].max(), y=0, text="DEFANSİF AĞIRLIKLI", showarrow=False, xanchor="right", font=dict(color="#92a8be"))
    fig.update_layout(height=520, margin=dict(l=10, r=10, t=50, b=10), xaxis_title=xl, yaxis_title=yl,
                      legend_title_text="", legend=dict(orientation="h", y=-0.18))
    st.plotly_chart(fig, width="stretch")


def render_position(C: dict[str, Any], pos: str) -> None:
    """Bir mevki: ilk 3, performans haritası, takım katkısı + radar, takım toplamları, kadrolardaki/serbest oyuncular."""
    B = base(C)
    allp = players(C, B)
    metrics = METRICS[pos]
    df = allp[allp["pos"] == pos]
    owned = df[df["Sahibi"] != FREE]
    if owned.empty:
        st.info("Bu mevkide sahipli oyuncu bulunamadı.")
        return
    color = POS_COLOR[pos]
    top = owned.sort_values("total_points", ascending=False).head(3)
    cols = st.columns(3)
    for i, (col, (_, r)) in enumerate(zip(cols, top.iterrows())):
        stats = " · ".join(f"{esc(lab)} <b>{float(r[m]):g}</b>" for lab, m in metrics[1:5])
        col.markdown(f'<div class="top3" style="--c:{color}"><span class="m">#{i + 1}</span> '
                     f'<span class="n">{esc(r["Oyuncu"])}</span><div class="s"><b>{esc(r["Sahibi"])}</b> • {esc(r["Kulüp"])} • '
                     f'{int(r["total_points"])} puan • {int(r["minutes"])} dk • form {float(r["form"]):g}</div>'
                     f'<div class="s" style="margin-top:6px">{stats}</div></div>', unsafe_allow_html=True)
    st.write("")
    if pos != "GKP":
        _scatter(df, pos, B)

    tbl = team_position_table(allp, pos, B["team_list"])
    c1, c2 = st.columns([1.15, 0.85])
    with c1:
        st.subheader(f"{POS_TR[pos]} katkısı")
        label = st.selectbox("Metrik", [l for l, _ in metrics], key=f"met_{pos}")
        field = dict(metrics)[label]
        fig = px.bar(tbl.sort_values(field), x=field, y="Takım", orientation="h", text_auto=".3g", color_discrete_sequence=[color])
        fig.update_layout(height=420, margin=dict(l=10, r=10, t=10, b=10), xaxis_title=label, yaxis_title="")
        st.plotly_chart(fig, width="stretch")
    with c2:
        st.subheader("İki takım karşılaştırma")
        team_list, my_name = B["team_list"], B["my_name"]
        a_col, b_col = st.columns(2)
        ta = a_col.selectbox("Takım A", team_list, index=team_list.index(my_name) if my_name in team_list else 0, key=f"ra_{pos}")
        tb = b_col.selectbox("Takım B", [t for t in team_list if t != ta], key=f"rb_{pos}")
        radar_m = metrics[:8]
        idx = tbl.set_index("Takım")
        ra, rb = idx.loc[ta], idx.loc[tb]
        labels = [l for l, _ in radar_m]
        fig = go.Figure()
        for row, name, c, dash in ((ra, ta, color, "solid"), (rb, tb, "#ff3b6b", "dash")):
            vals = [float(row[m]) / max(float(ra[m]), float(rb[m]), 0.01) for _, m in radar_m]
            raw = [float(row[m]) for _, m in radar_m]
            fig.add_trace(go.Scatterpolar(r=vals + vals[:1], theta=labels + labels[:1], name=name, fill="toself",
                                          line=dict(color=c, dash=dash), opacity=0.75, customdata=raw + raw[:1],
                                          hovertemplate="%{theta}: %{customdata:.3g}<extra>" + esc(name) + "</extra>"))
        fig.update_layout(polar=dict(radialaxis=dict(visible=False, range=[0, 1.05])), height=420,
                          margin=dict(l=30, r=30, t=20, b=20), legend=dict(orientation="h", y=-0.08))
        st.plotly_chart(fig, width="stretch")

    st.subheader(f"{POS_TR[pos]} istatistikleri (takım toplamı)")
    show = tbl[["Takım", "Oyuncu sayısı"] + [m for _, m in metrics]].rename(columns={m: l for l, m in metrics})
    table(show.round(2), hide_index=True)

    st.subheader(f"Kadrolardaki {POS_TR[pos].lower()} oyuncuları")
    cols_ = list(dict.fromkeys(["Oyuncu", "Sahibi", "Kulüp"] + [m for _, m in metrics] + ["minutes", "form"]))
    table(owned[cols_].sort_values("total_points", ascending=False)
          .rename(columns={m: l for l, m in metrics} | {"minutes": "Dk", "form": "Form"}).round(2),
          hide_index=True, max_rows=12, key=f"owned_all_{pos}")
    st.subheader("Serbest havuz · en iyiler")
    free = df[(df["Sahibi"] == FREE) & (df["status"] == "a")].sort_values("total_points", ascending=False)
    table(free[["Oyuncu", "Kulüp", "total_points", "form", "minutes", "xgi", "defensive_contribution"]]
          .rename(columns={"total_points": "Puan", "form": "Form", "minutes": "Dk", "xgi": "xGI", "defensive_contribution": "DefCon"}),
          hide_index=True, max_rows=8, key=f"free_all_{pos}")


def render_player_compare(C: dict[str, Any]) -> None:
    B = base(C)
    allp = players(C, B)
    st.subheader("Oyuncu karşılaştırma (90 dk başı, mevki içi yüzdelik)")
    pool = allp[allp["minutes"] > 0].sort_values("total_points", ascending=False)
    if pool.empty:
        st.info("Oyuncu verisi yok.")
        return
    label = {int(r.element): f"{r.Oyuncu} ({r.Kulüp}, {r.pos}) — {r.Sahibi}" for r in pool.itertuples()}
    pos_of = dict(zip(pool["element"].astype(int), pool["pos"]))
    ids = list(label)
    c1, c2 = st.columns(2)
    a = c1.selectbox("Oyuncu A", ids, format_func=label.get, key="pa")
    same = [e for e in ids if pos_of[e] == pos_of[a] and e != a]
    if not same:
        st.info("Bu mevkide karşılaştırılacak başka oyuncu yok.")
        return
    b = c2.selectbox("Oyuncu B (aynı mevki)", same, format_func=label.get, key="pb")
    comp = percentile_compare(allp, a, b)
    na, nb = label[a].split(" (")[0], label[b].split(" (")[0]
    if na == nb:
        nb = nb + " (B)"
    long = comp.melt(id_vars="Metrik", value_vars=["A yüzdelik", "B yüzdelik"], var_name="Oyuncu", value_name="Yüzdelik")
    long["Oyuncu"] = long["Oyuncu"].map({"A yüzdelik": na, "B yüzdelik": nb})
    fig = px.bar(long, x="Yüzdelik", y="Metrik", color="Oyuncu", barmode="group", orientation="h",
                 color_discrete_sequence=["#20dfbe", "#ff3b6b"], range_x=[0, 100])
    fig.update_layout(height=80 + 38 * len(comp), margin=dict(l=10, r=10, t=10, b=10), legend_title_text="",
                      yaxis={"categoryorder": "array", "categoryarray": list(comp["Metrik"])[::-1]}, legend=dict(orientation="h", y=-0.12))
    st.plotly_chart(fig, width="stretch")
    table(comp.rename(columns={"A": na, "B": nb, "A yüzdelik": f"{na} %", "B yüzdelik": f"{nb} %"}), hide_index=True)
    st.caption("Yüzdelik: aynı mevkide en az 270 dakika oynamış oyuncular içinde 90 dk başı değerin sırası (100 = en iyi).")


def render_xg(C: dict[str, Any]) -> None:
    B = base(C)
    allp = players(C, B)
    st.subheader("xG sapması: şanslı mı, gerçekten iyi mi?")
    st.caption("Gerçek gol+asist ile beklenen (xGI) arasındaki fark. Büyük pozitif fark çoğu zaman sürdürülemez "
               "(düşüş riski); büyük negatif fark 'şanssız ama tehlikeli' oyuncuyu gösterir — waiver için değerli.")
    att = allp[(allp["pos"].isin(["MID", "FWD", "DEF"])) & (allp["minutes"] >= 270)]
    only = st.radio("Göster", ["Herkes", "Boştakiler", "Kadrolardakiler"], horizontal=True, key="xg_only")
    if only == "Boştakiler":
        att = att[att["Sahibi"] == FREE]
    elif only == "Kadrolardakiler":
        att = att[att["Sahibi"] != FREE]
    cols_ = ["Oyuncu", "pos", "Kulüp", "Sahibi", "G+A", "xgi", "G+A − xGI", "total_points"]
    ren = {"pos": "Mevki", "xgi": "xGI", "total_points": "Puan"}
    st.markdown("**🔻 Beklentinin altında (yükseliş adayı)**")
    table(att.sort_values("G+A − xGI").head(12)[cols_].rename(columns=ren), hide_index=True)
    st.markdown("**🔺 Beklentinin üstünde (düşüş riski)**")
    table(att.sort_values("G+A − xGI", ascending=False).head(12)[cols_].rename(columns=ren), hide_index=True)