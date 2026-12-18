"""🔬 Teknik analiz (İstatistik sekmesi altında): eski GW1-GW5 HTML raporunun canlı sürümü + yeni modüller."""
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
from fpldraft.ui import load_element_status

CSS = """<style>
.odd{border:1px solid rgba(127,127,127,.3);border-radius:14px;padding:12px 14px;position:relative;overflow:hidden;min-height:118px}
.odd:after{content:"";position:absolute;width:80px;height:80px;border-radius:50%;right:-26px;top:-26px;background:var(--c);opacity:.18}
.odd .i{font-size:22px}.odd .t{font-size:.68rem;text-transform:uppercase;letter-spacing:.06em;opacity:.7}
.odd .b{font-size:1.05rem;font-weight:800;margin:4px 0 2px}.odd .d{font-size:.78rem;opacity:.8}
.top3{border:1px solid rgba(127,127,127,.3);border-radius:14px;padding:12px 14px;border-top:4px solid var(--c)}
.top3 .m{font-size:1.6rem;font-weight:900;color:var(--c)}.top3 .n{font-size:1.15rem;font-weight:800}
.top3 .s{font-size:.75rem;opacity:.75}
</style>"""


@st.cache_data(ttl=3600, show_spinner=False)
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


def render_analysis(C: dict[str, Any]) -> None:
    st.markdown(CSS, unsafe_allow_html=True)
    bootstrap, game, details = C["bootstrap"] or {}, C["game"] or {}, C["details"] or {}
    league_id, my_entry = C["league_id"], C["team_id"]
    names, api_ids = league_maps(details)
    if not names:
        st.error("Lig takımları alınamadı.")
        return
    team_list = list(names.values())
    color_of = {t: TEAM_COLORS[i % len(TEAM_COLORS)] for i, t in enumerate(team_list)} | {FREE: "#f7d56b"}
    entry_to_name = {api_ids[le]: n for le, n in names.items()}
    my_name = entry_to_name.get(my_entry, team_list[0])

    current = int(game.get("current_event") or 1)
    finished_gw = current if game.get("current_event_finished") else current - 1
    summary = league_summary(details)
    hist_gws = tuple(range(1, max(finished_gw, 0) + 1))

    owner_name: dict[int, str] = {}
    try:
        status = load_element_status(league_id)
    except DraftAPIError:
        status = None
    rows = status.get("element_status", []) if isinstance(status, dict) else (status or [])
    for r in rows:
        if isinstance(r, dict) and r.get("element") is not None and r.get("owner"):
            owner_name[int(r["element"])] = entry_to_name.get(int(r["owner"]), names.get(int(r["owner"]), FREE))

    with st.spinner(f"{len(hist_gws)} GW'lik kadro ve puan geçmişi alınıyor (ilk açılışta biraz sürebilir)..."):
        picks_raw, live_by_gw = load_history(tuple(api_ids.values()), hist_gws) if hist_gws else ({}, {})
    if not owner_name and hist_gws:
        for le, eid in api_ids.items():
            for p in (picks_raw.get((eid, hist_gws[-1])) or {}).get("picks", []):
                owner_name[int(p["element"])] = names[le]
    players = player_frame(bootstrap, owner_name)
    pos_by = {int(e["id"]): int(e.get("element_type") or 0) for e in bootstrap.get("elements", []) if isinstance(e, dict)}
    picks_le = {(le, g): picks_raw.get((eid, g)) for le, eid in api_ids.items() for g in hist_gws}
    eff = lineup_efficiency(details, picks_le, live_by_gw, pos_by)

    st.caption(f"GW1–GW{finished_gw} • sezon toplamları oyuncuların tüm sezonunu, sahiplik güncel kadroyu yansıtır")
    tabs = st.tabs(["🏆 Lig özeti", "🧤 Kaleci", "🛡️ Defans", "🎯 Orta saha", "⚡ Forvet",
                    "📐 Kadro verimi", "🔬 Oyuncu karşılaştır", "📈 xG sapması", "🧾 Denetim"])

    # ---------------------------------------------------------- lig özeti
    with tabs[0]:
        if summary.empty:
            st.info("Henüz biten H2H maçı yok.")
        else:
            c1, c2 = st.columns([1.25, 0.75])
            with c1:
                st.subheader("Puan durumu")
                st.dataframe(summary[["#", "Takım", "G-B-M", "Lig puanı", "PF", "PA", "Ort.", "σ", "All-play %", "Şans"]],
                             hide_index=True, width="stretch", height=460)
            with c2:
                s = summary
                kp = [("Lider", s.iloc[0]["Takım"], f"{s.iloc[0]['Lig puanı']} puan"),
                      ("En yüksek PF", s.sort_values("PF").iloc[-1]["Takım"], str(s["PF"].max())),
                      ("All-play lideri", s.sort_values("All-play %").iloc[-1]["Takım"], f"%{s['All-play %'].max()}"),
                      ("En istikrarlı", s.sort_values("σ").iloc[0]["Takım"], f"σ {s['σ'].min()}"),
                      ("En şanslı", s.sort_values("Şans").iloc[-1]["Takım"], f"{s['Şans'].max():+.2f}"),
                      ("En şanssız", s.sort_values("Şans").iloc[0]["Takım"], f"{s['Şans'].min():+.2f}")]
                for i in range(0, 6, 2):
                    a, b = st.columns(2)
                    for col, (lab, val, note) in zip((a, b), kp[i:i + 2]):
                        col.markdown(f'<div class="odd" style="--c:#20dfbe;min-height:96px"><div class="t">{lab}</div>'
                                     f'<div class="b">{val}</div><div class="d">{note}</div></div>', unsafe_allow_html=True)
                        col.write("")
            st.subheader("Haftalık skor ısı haritası")
            heat = pd.DataFrame({r["Takım"]: dict(zip([f"GW{g}" for g in r["gws"]], r["scores"]))
                                 for _, r in summary.iterrows()}).T
            heat = heat[sorted(heat.columns, key=lambda c: int(c[2:]))]
            fig = px.imshow(heat, text_auto=True, aspect="auto", color_continuous_scale="RdYlGn")
            fig.update_layout(margin=dict(l=10, r=10, t=10, b=10), height=90 + 30 * len(heat), coloraxis_showscale=False)
            st.plotly_chart(fig, width="stretch")

            st.subheader("İlginç istatistikler ve uç değerler")
            autosubs = eff.groupby("Takım")["Auto-sub"].sum().to_dict() if not eff.empty else None
            cards = oddities(summary, autosubs)
            for i in range(0, len(cards), 4):
                cols = st.columns(4)
                for col, c in zip(cols, cards[i:i + 4]):
                    col.markdown(f'<div class="odd" style="--c:{c["renk"]}"><div class="i">{c["icon"]}</div>'
                                 f'<div class="t">{c["Başlık"]}</div><div class="b">{c["Takım"]}</div>'
                                 f'<div class="d">{c["Detay"]}</div></div>', unsafe_allow_html=True)
                st.write("")
            st.subheader("Lig istatistikleri (güncel kadro, sezon toplamı)")
            owned = players[players["Sahibi"] != FREE]
            if owned.empty:
                st.info("Sahiplik verisi alınamadı.")
            else:
                matrix = owned.groupby("Sahibi").agg(**{
                    "Toplam puan": ("total_points", "sum"), "Clean sheet": ("clean_sheets", "sum"),
                    "Gol": ("goals_scored", "sum"), "Asist": ("assists", "sum"), "xGI": ("xgi", "sum"),
                    "DefCon": ("defensive_contribution", "sum"), "Bonus": ("bonus", "sum"), "BPS": ("bps", "sum"),
                    "Kurtarış": ("saves", "sum"), "Dakika": ("minutes", "sum"),
                }).round(1).reset_index().rename(columns={"Sahibi": "Takım"}).sort_values("Toplam puan", ascending=False)
                st.dataframe(matrix, hide_index=True, width="stretch")
                pos_pts = owned.pivot_table(index="Sahibi", columns="pos", values="total_points", aggfunc="sum").fillna(0)
                pos_pts = pos_pts.reindex(columns=["GKP", "DEF", "MID", "FWD"]).fillna(0).rename(columns=POS_TR)
                fig = px.bar(pos_pts.reset_index().melt(id_vars="Sahibi", var_name="Mevki", value_name="Puan"),
                             x="Puan", y="Sahibi", color="Mevki", orientation="h", title="Kadro puanının mevkilere dağılımı",
                             color_discrete_map={POS_TR[k]: v for k, v in POS_COLOR.items()})
                fig.update_layout(margin=dict(l=10, r=10, t=50, b=10), height=420, yaxis_title="", legend_title_text="",
                                  yaxis={"categoryorder": "total ascending"})
                st.plotly_chart(fig, width="stretch")

    # ---------------------------------------------------------- mevki sekmeleri
    def scatter(df: pd.DataFrame, pos: str) -> None:
        shown = st.multiselect("Takımlar", team_list + [FREE], default=team_list + [FREE], key=f"sc_{pos}")
        base = df[df["minutes"] > 0].copy()
        if base.empty:
            return
        if pos == "FWD":
            x, y = "xgi", "G+A"
            title, xl, yl = "Beklenen ve gerçekleşen gol katkısı", "xGI (xG + xA) →", "Gol + asist →"
        else:
            base["Defans skoru"] = def_scores(base, pos).round(1)
            x, y = "Defans skoru", "xgi"
            title = "Defansif ve ofansif performans haritası"
            xl = "Defansif bileşik skor (%60 DefCon + %40 CS) →" if pos == "DEF" else "Normalize DefCon →"
            yl = "xGI (xG + xA) →"
        if not shown:
            st.info("En az bir takım seç.")
            return
        view = base[base["Sahibi"].isin(shown)]
        fig = px.scatter(view, x=x, y=y, color="Sahibi", color_discrete_map=color_of, hover_name="Oyuncu",
                         hover_data={"Kulüp": True, "total_points": True, "expected_goals": ":.2f",
                                     "expected_assists": ":.2f", "defensive_contribution": True, "Sahibi": False},
                         title=title)
        fig.update_traces(marker=dict(size=10, line=dict(width=1, color="rgba(255,255,255,.6)")))
        if pos == "FWD":
            m = float(max(base[x].max(), base[y].max(), 1)) + 0.5
            fig.add_shape(type="line", x0=0, y0=0, x1=m, y1=m, line=dict(dash="dash", color="#9aa7b0"))
            fig.add_annotation(x=m * 0.18, y=m * 0.9, text="BEKLENTİNİN ÜZERİNDE", showarrow=False, font=dict(color="#20dfbe"))
            fig.add_annotation(x=m * 0.85, y=m * 0.1, text="BEKLENTİNİN ALTINDA", showarrow=False, font=dict(color="#ff6178"))
        else:
            xm, ym = float(base[x].median()), float(base[y].median())
            fig.add_vline(x=xm, line_dash="dash", line_color="#8ea4ba")
            fig.add_hline(y=ym, line_dash="dash", line_color="#8ea4ba")
            fig.add_annotation(x=base[x].max(), y=base[y].max(), text="İKİ YÖNLÜ ELİT", showarrow=False,
                               xanchor="right", font=dict(color=POS_COLOR[pos]))
            fig.add_annotation(x=0, y=base[y].max(), text="OFANSİF AĞIRLIKLI", showarrow=False, xanchor="left",
                               font=dict(color="#ffad57"))
            fig.add_annotation(x=base[x].max(), y=0, text="DEFANSİF AĞIRLIKLI", showarrow=False, xanchor="right",
                               font=dict(color="#92a8be"))
        fig.update_layout(height=560, margin=dict(l=10, r=10, t=50, b=10), xaxis_title=xl, yaxis_title=yl,
                          legend_title_text="")
        st.plotly_chart(fig, width="stretch")

    def position_tab(pos: str) -> None:
        metrics = METRICS[pos]
        df = players[players["pos"] == pos]
        owned = df[df["Sahibi"] != FREE]
        if owned.empty:
            st.info("Bu mevkide sahipli oyuncu bulunamadı.")
            return
        color = POS_COLOR[pos]
        top = owned.sort_values("total_points", ascending=False).head(3)
        cols = st.columns(3)
        for i, (col, (_, r)) in enumerate(zip(cols, top.iterrows())):
            stats = " · ".join(f"{lab} <b>{float(r[m]):g}</b>" for lab, m in metrics[1:5])
            col.markdown(f'<div class="top3" style="--c:{color}"><span class="m">#{i + 1}</span> '
                         f'<span class="n">{r["Oyuncu"]}</span><div class="s"><b>{r["Sahibi"]}</b> • {r["Kulüp"]} • '
                         f'{int(r["total_points"])} puan • {int(r["minutes"])} dk • form {float(r["form"]):g}</div>'
                         f'<div class="s" style="margin-top:6px">{stats}</div></div>', unsafe_allow_html=True)
        st.write("")
        if pos != "GKP":
            scatter(df, pos)

        table = team_position_table(players, pos, team_list)
        c1, c2 = st.columns([1.15, 0.85])
        with c1:
            st.subheader(f"{POS_TR[pos]} katkısı")
            label = st.selectbox("Metrik", [l for l, _ in metrics], key=f"met_{pos}")
            field = dict(metrics)[label]
            fig = px.bar(table.sort_values(field), x=field, y="Takım", orientation="h", text_auto=".3g",
                         color_discrete_sequence=[color])
            fig.update_layout(height=430, margin=dict(l=10, r=10, t=10, b=10), xaxis_title=label, yaxis_title="")
            st.plotly_chart(fig, width="stretch")
        with c2:
            st.subheader("İki takım karşılaştırma")
            a_col, b_col = st.columns(2)
            ta = a_col.selectbox("Takım A", team_list, index=team_list.index(my_name) if my_name in team_list else 0,
                                 key=f"ra_{pos}")
            tb = b_col.selectbox("Takım B", [t for t in team_list if t != ta], key=f"rb_{pos}")
            radar_m = metrics[:8]
            idx = table.set_index("Takım")
            ra, rb = idx.loc[ta], idx.loc[tb]
            labels = [l for l, _ in radar_m]
            fig = go.Figure()
            for row, name, c, dash in ((ra, ta, color, "solid"), (rb, tb, "#ff3b6b", "dash")):
                vals = [float(row[m]) / max(float(ra[m]), float(rb[m]), 0.01) for _, m in radar_m]
                raw = [float(row[m]) for _, m in radar_m]
                fig.add_trace(go.Scatterpolar(r=vals + vals[:1], theta=labels + labels[:1], name=name, fill="toself",
                                              line=dict(color=c, dash=dash), opacity=0.75, customdata=raw + raw[:1],
                                              hovertemplate="%{theta}: %{customdata:.3g}<extra>" + name + "</extra>"))
            fig.update_layout(polar=dict(radialaxis=dict(visible=False, range=[0, 1.05])), height=430,
                              margin=dict(l=30, r=30, t=20, b=20), legend=dict(orientation="h", y=-0.08))
            st.plotly_chart(fig, width="stretch")

        st.subheader(f"{POS_TR[pos]} istatistikleri (takım toplamı)")
        show = table[["Takım", "Oyuncu sayısı"] + [m for _, m in metrics]].rename(columns={m: l for l, m in metrics})
        st.dataframe(show.round(2), hide_index=True, width="stretch")

        c3, c4 = st.columns([1.2, 0.8])
        with c3:
            st.subheader(f"Kadrolardaki {POS_TR[pos].lower()} oyuncuları")
            cols_ = list(dict.fromkeys(["Oyuncu", "Sahibi", "Kulüp"] + [m for _, m in metrics] + ["minutes", "form"]))
            st.dataframe(owned[cols_].sort_values("total_points", ascending=False)
                         .rename(columns={m: l for l, m in metrics} | {"minutes": "Dk", "form": "Form"}).round(2),
                         hide_index=True, width="stretch", height=420)
        with c4:
            st.subheader("Serbest havuz • en iyiler")
            free = df[(df["Sahibi"] == FREE) & (df["status"] == "a")].sort_values("total_points", ascending=False).head(12)
            st.dataframe(free[["Oyuncu", "Kulüp", "total_points", "form", "minutes", "xgi", "defensive_contribution"]]
                         .rename(columns={"total_points": "Puan", "form": "Form", "minutes": "Dk", "xgi": "xGI",
                                          "defensive_contribution": "DefCon"}),
                         hide_index=True, width="stretch", height=420)

    for tab, pos in zip(tabs[1:5], ["GKP", "DEF", "MID", "FWD"]):
        with tab:
            position_tab(pos)

    # ---------------------------------------------------------- kadro verimi
    with tabs[5]:
        st.subheader("Kadro verimi: resmi skor vs. o haftanın optimal ilk 11'i")
        if eff.empty:
            st.info("Kadro geçmişi alınamadı.")
        else:
            agg = eff.groupby("Takım").agg(**{"Resmi": ("Resmi", "sum"), "Optimal XI": ("Optimal XI", "sum"),
                                              "Kaçan puan": ("Kaçan puan", "sum"),
                                              "Yedekte kalan": ("Yedekte kalan", "sum"),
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
            st.dataframe(agg, hide_index=True, width="stretch")
            fig = px.bar(agg.sort_values("Kaçan puan"), x="Kaçan puan", y="Takım", orientation="h", color="Verim %",
                         color_continuous_scale="RdYlGn", title="Sezon boyunca yanlış ilk 11 yüzünden kaçan puan")
            fig.update_layout(height=430, margin=dict(l=10, r=10, t=50, b=10), yaxis_title="")
            st.plotly_chart(fig, width="stretch")
            fig = px.line(eff.sort_values("GW"), x="GW", y="Verim %", color="Takım", markers=True,
                          color_discrete_map=color_of, title="Haftalık verim %")
            fig.update_layout(height=420, margin=dict(l=10, r=10, t=50, b=10), legend_title_text="", hovermode="x unified")
            st.plotly_chart(fig, width="stretch")
            st.caption("Optimal XI: o haftanın 15 kişilik kadrosundan Draft kurallarına (1 GK, 3-5 DEF, 2-5 MID, 1-3 FWD) "
                       "uygun en yüksek puanlı 11. Resmi skor H2H sonucundan alınır (auto-sub dahil). "
                       "Yedekte kalan: auto-sub ile girmeyen yedeklerin puanı.")

    # ---------------------------------------------------------- oyuncu karşılaştır
    with tabs[6]:
        st.subheader("Oyuncu karşılaştırma (90 dk başı, mevki içi yüzdelik)")
        pool = players[players["minutes"] > 0].sort_values("total_points", ascending=False)
        if pool.empty:
            st.info("Oyuncu verisi yok.")
        else:
            label = {int(r.element): f"{r.Oyuncu} ({r.Kulüp}, {r.pos}) — {r.Sahibi}" for r in pool.itertuples()}
            pos_of = dict(zip(pool["element"].astype(int), pool["pos"]))
            ids = list(label)
            c1, c2 = st.columns(2)
            a = c1.selectbox("Oyuncu A", ids, format_func=label.get, key="pa")
            same = [e for e in ids if pos_of[e] == pos_of[a] and e != a]
            if not same:
                st.info("Bu mevkide karşılaştırılacak başka oyuncu yok.")
            else:
                b = c2.selectbox("Oyuncu B (aynı mevki)", same, format_func=label.get, key="pb")
                comp = percentile_compare(players, a, b)
                na, nb = label[a].split(" (")[0], label[b].split(" (")[0]
                if na == nb:
                    nb = nb + " (B)"
                long = comp.melt(id_vars="Metrik", value_vars=["A yüzdelik", "B yüzdelik"], var_name="Oyuncu",
                                 value_name="Yüzdelik")
                long["Oyuncu"] = long["Oyuncu"].map({"A yüzdelik": na, "B yüzdelik": nb})
                fig = px.bar(long, x="Yüzdelik", y="Metrik", color="Oyuncu", barmode="group", orientation="h",
                             color_discrete_sequence=["#20dfbe", "#ff3b6b"], range_x=[0, 100])
                fig.update_layout(height=80 + 38 * len(comp), margin=dict(l=10, r=10, t=10, b=10), legend_title_text="",
                                  yaxis={"categoryorder": "array", "categoryarray": list(comp["Metrik"])[::-1]})
                st.plotly_chart(fig, width="stretch")
                st.dataframe(comp.rename(columns={"A": na, "B": nb, "A yüzdelik": f"{na} %", "B yüzdelik": f"{nb} %"}),
                             hide_index=True, width="stretch")
                st.caption("Yüzdelik: aynı mevkide en az 270 dakika oynamış oyuncular içinde 90 dk başı değerin sırası "
                           "(100 = en iyi).")

    # ---------------------------------------------------------- xG sapması
    with tabs[7]:
        st.subheader("xG sapması: şanslı mı, gerçekten iyi mi?")
        st.caption("Gerçek gol+asist ile beklenen (xGI) arasındaki fark. Büyük pozitif fark çoğu zaman sürdürülemez "
                   "(düşüş riski); büyük negatif fark 'şanssız ama tehlikeli' oyuncuyu gösterir — waiver için değerli.")
        att = players[(players["pos"].isin(["MID", "FWD", "DEF"])) & (players["minutes"] >= 270)]
        only = st.radio("Göster", ["Herkes", "Boştakiler", "Kadrolardakiler"], horizontal=True, key="xg_only")
        if only == "Boştakiler":
            att = att[att["Sahibi"] == FREE]
        elif only == "Kadrolardakiler":
            att = att[att["Sahibi"] != FREE]
        cols_ = ["Oyuncu", "pos", "Kulüp", "Sahibi", "G+A", "xgi", "G+A − xGI", "total_points", "minutes"]
        ren = {"pos": "Mevki", "xgi": "xGI", "total_points": "Puan", "minutes": "Dk"}
        c1, c2 = st.columns(2)
        c1.markdown("**🔻 Beklentinin altında (yükseliş adayı)**")
        c1.dataframe(att.sort_values("G+A − xGI").head(12)[cols_].rename(columns=ren), hide_index=True, width="stretch")
        c2.markdown("**🔺 Beklentinin üstünde (düşüş riski)**")
        c2.dataframe(att.sort_values("G+A − xGI", ascending=False).head(12)[cols_].rename(columns=ren),
                     hide_index=True, width="stretch")

    # ---------------------------------------------------------- denetim
    with tabs[8]:
        st.subheader("Veri denetimi")
        st.caption("Her takım × GW için resmi H2H skoru, kadronun o haftaki canlı puanlarından auto-sub dahil "
                   "yeniden hesaplanır.")
        audit = []
        for (le, gw), payload in picks_le.items():
            pts = {e: p for e, (p, _m) in live_by_gw.get(gw, {}).items()}
            plist = (payload or {}).get("picks", [])
            if not plist or not pts or eff.empty:
                continue
            subs = (payload or {}).get("subs", []) or []
            xi = {int(p["element"]) for p in plist if int(p.get("position") or 99) <= 11}
            xi = (xi - {int(s["element_out"]) for s in subs if s.get("element_out") is not None}) | \
                 {int(s["element_in"]) for s in subs if s.get("element_in") is not None}
            off = eff[(eff["le"] == le) & (eff["GW"] == gw)]["Resmi"]
            if off.empty:
                continue
            calc = sum(pts.get(e, 0) for e in xi)
            audit.append({"Takım": names[le], "GW": gw, "Hesaplanan": calc, "Resmi": int(off.iloc[0]),
                          "Fark": calc - int(off.iloc[0])})
        audit_df = pd.DataFrame(audit)
        if audit_df.empty:
            st.info("Denetlenecek veri yok.")
        else:
            ok = int((audit_df["Fark"] == 0).sum())
            st.metric("Tutarlı kayıt", f"{ok}/{len(audit_df)}")
            bad = audit_df[audit_df["Fark"] != 0]
            if bad.empty:
                st.success("Tüm takım × GW skorları canlı puanlarla birebir tutuyor.")
            else:
                st.warning("Uyuşmayan kayıtlar (genelde sonradan düzeltilen bonus/istatistiklerden kaynaklanır):")
                st.dataframe(bad.sort_values(["GW", "Takım"]), hide_index=True, width="stretch")
            st.markdown("**Auto-sub geçmişi**")
            st.dataframe(eff.pivot_table(index="Takım", columns="GW", values="Auto-sub", aggfunc="sum").fillna(0).astype(int),
                         width="stretch")
