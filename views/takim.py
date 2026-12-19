"""👥 Takım istatistikleri: lig özeti, form, ödüller, rekabet, kadrolar, karşılaştırma, kadro gücü, verim."""
from __future__ import annotations

from typing import Any

import pandas as pd
import plotly.express as px
import streamlit as st

from fpldraft.analysis_view import render_efficiency, render_league_summary, render_squad_strength
from fpldraft.analytics import (
    bench_points_from_picks,
    entry_api_id,
    entry_name,
    official_match_points,
    points_trend,
    transfer_efficiency,
)
from fpldraft.api import DraftAPIError
from fpldraft.insights import finished_results, form_table, gameweek_awards, luck_table, rivalry, season_awards
from fpldraft.ui import (
    ctx,
    insight_card,
    load_comparison_data,
    load_live_bundle,
    load_squad_bundle,
    load_transactions,
    render_squad,
    table,
)

C = ctx()
team_id, league_id, event = C["team_id"], C["league_id"], C["event"]
details, entries, entry_ids, entry_pairs = C["details"], C["entries"], C["entry_ids"], C["entry_pairs"]
my_le = C["my_league_entry_id"]
all_match_gws = sorted(
    {
        int(row.get("event") or row.get("event_id") or row.get("gameweek"))
        for row in (details.get("matches") or details.get("league_matches") or [])
        if isinstance(row, dict) and (row.get("event") or row.get("event_id") or row.get("gameweek"))
    }
)

SECTIONS = ["📋 Özet", "📈 Form", "🏆 Ödüller", "⚔️ Rekabet", "👥 Kadrolar", "🔀 Karşılaştır", "💪 Kadro gücü", "📐 Verim"]
section = st.segmented_control("Bölüm", SECTIONS, default=SECTIONS[0], key="team_section", label_visibility="collapsed") or SECTIONS[0]


def _insight_cards() -> list[str]:
    cards: list[str] = []
    try:
        luck = luck_table(details)
        if not luck.empty and {"Takım", "Şans"} <= set(luck.columns):
            top = luck.sort_values("Şans", ascending=False).iloc[0]
            low = luck.sort_values("Şans").iloc[0]
            cards.append(insight_card("🍀", "En şanslı", top["Takım"], f"Şans {float(top['Şans']):+.1f} galibiyet"))
            cards.append(insight_card("🌧️", "En şanssız", low["Takım"], f"Şans {float(low['Şans']):+.1f} galibiyet"))
    except Exception:
        pass
    try:
        form = form_table(details, last=5)
        if not form.empty and "Takım" in form.columns:
            row = form.iloc[0]
            last_col = next((c for c in form.columns if str(c).startswith("Son ")), None)
            detail = f"{row[last_col]}" if last_col else ""
            if "Form puanı" in form.columns:
                detail = (detail + f" · {int(row['Form puanı'])} puan").strip(" ·")
            cards.append(insight_card("🔥", "Formda (son 5)", row["Takım"], detail))
    except Exception:
        pass
    try:
        rec = next((a for a in season_awards(details) if "yüksek skor" in str(a.get("Ödül", ""))), None)
        if rec:
            cards.append(insight_card("🚀", "Sezon rekoru", rec.get("Takım", ""), rec.get("Detay", "")))
    except Exception:
        pass
    return cards


# ---------------------------------------------------------------- Özet
if section == SECTIONS[0]:
    cards = _insight_cards()
    for i in range(0, len(cards), 4):
        cols = st.columns(4)
        for col, html_card in zip(cols, cards[i:i + 4]):
            col.markdown(html_card, unsafe_allow_html=True)
    st.write("")
    render_league_summary(C)

# ---------------------------------------------------------------- Form
elif section == SECTIONS[1]:
    form = form_table(details, last=5)
    if form.empty:
        st.info("Henüz biten H2H maçı yok.")
    else:
        table(form, hide_index=True)
        st.caption("🟢 galibiyet · 🟡 beraberlik · 🔴 yenilgi. Form puanı son 5 maçta G=3, B=1. Seri: son maçlardan aynı sonucun tekrar sayısı.")
        results_all = finished_results(details)
        if not results_all.empty:
            cumulative = results_all.sort_values("GW").copy()
            cumulative["Lig puanı"] = cumulative["Sonuç"].map({"G": 3, "B": 1, "M": 0})
            cumulative["Kümülatif lig puanı"] = cumulative.groupby("entry_id")["Lig puanı"].cumsum()
            fig = px.line(cumulative, x="GW", y="Kümülatif lig puanı", color="Takım", markers=True, title="Sezon yarışı (kümülatif lig puanı)")
            fig.update_layout(legend_title_text="", margin=dict(l=10, r=10, t=50, b=10), hovermode="x unified")
            st.plotly_chart(fig, width="stretch")

# ---------------------------------------------------------------- Ödüller
elif section == SECTIONS[2]:
    season = season_awards(details)
    if not season:
        st.info("Henüz biten H2H maçı yok.")
    else:
        finished_gws = sorted(finished_results(details)["GW"].unique().tolist())
        st.markdown("**Sezon rekorları**")
        table(pd.DataFrame(season), hide_index=True)
        award_gw = finished_gws[-1]
        if len(finished_gws) > 1:
            award_gw = st.select_slider("Haftanın ödülleri · GW", options=finished_gws, value=finished_gws[-1])
        st.markdown(f"**GW{award_gw} ödülleri**")
        table(pd.DataFrame(gameweek_awards(details, award_gw)), hide_index=True)

# ---------------------------------------------------------------- Rekabet
elif section == SECTIONS[3]:
    rival_ids = list(entry_ids)
    if len(rival_ids) < 2:
        st.info("Rekabet için en az iki takım gerekir.")
    else:
        my_index = rival_ids.index(my_le) if my_le in rival_ids else 0
        rc1, rc2 = st.columns(2)
        team_a = rc1.selectbox("Takım A", rival_ids, index=my_index, format_func=lambda e: entry_name(entries[e]), key="rival_a")
        others = [e for e in rival_ids if e != team_a]
        team_b = rc2.selectbox("Takım B", others, format_func=lambda e: entry_name(entries[e]), key="rival_b")
        hist, summary = rivalry(details, team_a, team_b)
        m1, m2, m3, m4 = st.columns(4)
        m1.metric(f"{entry_name(entries[team_a])} G", summary["G"])
        m2.metric("Beraberlik", summary["B"])
        m3.metric(f"{entry_name(entries[team_b])} G", summary["M"])
        m4.metric("Toplam skor", f"{summary['Atılan']}–{summary['Yenen']}")
        if hist.empty:
            st.caption("Bu sezon aralarında biten maç yok.")
        else:
            table(hist.rename(columns={"Skor A": entry_name(entries[team_a]), "Skor B": entry_name(entries[team_b])}), hide_index=True)
        all_res = finished_results(details)
        both = all_res[all_res["entry_id"].isin([team_a, team_b])]
        if not both.empty:
            fig = px.line(both, x="GW", y="Puan", color="Takım", markers=True, title="Aynı haftalarda puanlar")
            fig.update_layout(legend_title_text="", margin=dict(l=10, r=10, t=50, b=10), hovermode="x unified")
            st.plotly_chart(fig, width="stretch")

# ---------------------------------------------------------------- Kadrolar
elif section == SECTIONS[4]:
    squad_gw_options = sorted(set(all_match_gws) | {event})
    if len(squad_gw_options) > 1:
        selected_squad_gw = st.select_slider("Kadro Gameweek", options=squad_gw_options, value=event)
    else:
        selected_squad_gw = squad_gw_options[0]
    squad_team_ids = list(entry_ids)
    selected_squad_team = st.selectbox(
        "Takım", options=squad_team_ids, index=squad_team_ids.index(my_le) if my_le in squad_team_ids else 0,
        format_func=lambda entry_id: entry_name(entries[entry_id]),
    )
    selected_squad_ids = [selected_squad_team]
    if st.checkbox("İki takımı yan yana göster"):
        second_options = [e for e in squad_team_ids if e != selected_squad_team]
        if second_options:
            selected_squad_ids.append(st.selectbox("İkinci takım", options=second_options, format_func=lambda e: entry_name(entries[e])))
    try:
        pairs = tuple((e, entry_api_id(entries[e])) for e in selected_squad_ids)
        bundle = load_squad_bundle(pairs, selected_squad_gw)
        for column, squad_entry_id in zip(st.columns(len(selected_squad_ids)), selected_squad_ids, strict=True):
            with column:
                recorded = official_match_points(details, selected_squad_gw, squad_entry_id) if selected_squad_gw != event else None
                render_squad(squad_entry_id, entry_name(entries[squad_entry_id]), bundle, recorded)
    except DraftAPIError as exc:
        st.warning(f"Kadro verisi alınamadı: {exc}")

# ---------------------------------------------------------------- Karşılaştır
elif section == SECTIONS[5]:
    options = {entry_name(row): entry_id for entry_id, row in entries.items()}
    default_names = [name for name, le in options.items() if entry_api_id(entries[le]) == team_id]
    for name in options:
        if len(default_names) >= 2:
            break
        if name not in default_names:
            default_names.append(name)
    selected_names = st.multiselect("Karşılaştırılacak takımlar (en fazla 4)", list(options), default=default_names, max_selections=4)
    selected_ids = tuple(options[name] for name in selected_names)
    if not selected_ids:
        st.info("Grafikleri görmek için en az bir takım seçin.")
    else:
        if event > 1:
            gw_start, gw_end = st.slider("Analiz GW aralığı", min_value=1, max_value=event, value=(max(1, event - 7), event))
        else:
            gw_start = gw_end = 1
        gameweeks = tuple(range(gw_start, gw_end + 1))
        try:
            with st.spinner("Karşılaştırma verileri hazırlanıyor…"):
                comparison = load_comparison_data(tuple((e, entry_api_id(entries[e])) for e in selected_ids), gameweeks)
        except DraftAPIError as exc:
            st.warning(f"Karşılaştırma verisi alınamadı: {exc}")
            comparison = {"picks": {}, "event_points": {}}
        try:
            live_scores = load_live_bundle(league_id, event, entry_pairs).get("scores", {})
        except DraftAPIError:
            live_scores = {}
        trend = points_trend(details, live_scores, event)
        trend = trend[trend["entry_id"].isin(selected_ids) & trend["GW"].between(gw_start, gw_end)] if not trend.empty else trend
        if not trend.empty:
            fig = px.line(trend, x="GW", y="Puan", color="Takım", markers=True, title="GW puan trendi")
            fig.update_layout(legend_title_text="", margin=dict(l=10, r=10, t=50, b=10), hovermode="x unified")
            st.plotly_chart(fig, width="stretch")
        bench_rows: list[dict[str, Any]] = []
        for e in selected_ids:
            for gw in gameweeks:
                picks = comparison["picks"].get((e, gw)); points = comparison["event_points"].get(gw)
                if picks is not None and points is not None:
                    bench_rows.append({"GW": gw, "Takım": entry_name(entries[e]), "Bench puanı": bench_points_from_picks(picks, points)})
        if bench_rows:
            fig = px.bar(pd.DataFrame(bench_rows), x="GW", y="Bench puanı", color="Takım", barmode="group", title="Yedekte kalan puan")
            fig.update_layout(legend_title_text="", margin=dict(l=10, r=10, t=50, b=10))
            st.plotly_chart(fig, width="stretch")
        try:
            efficiency = transfer_efficiency(load_transactions(league_id), comparison["event_points"], entries, window=3)
        except DraftAPIError:
            efficiency = pd.DataFrame()
        efficiency = efficiency[efficiency["entry_id"].isin(selected_ids)] if not efficiency.empty else efficiency
        if not efficiency.empty:
            fig = px.bar(efficiency, x="Takım", y="Net transfer puanı", color="Olumlu transfer %", color_continuous_scale="RdYlGn",
                         text="Değerlendirilen işlem", title="Transfer verimi (işlemden sonraki 3 GW net puan)")
            fig.update_layout(margin=dict(l=10, r=10, t=50, b=10), coloraxis_colorbar_title="Olumlu %")
            st.plotly_chart(fig, width="stretch")
            st.caption("Net transfer puanı = gelen oyuncunun işlem GW'sinden başlayan 3 GW puanı − giden oyuncunun aynı dönemdeki puanı.")

# ---------------------------------------------------------------- Kadro gücü
elif section == SECTIONS[6]:
    render_squad_strength(C)

# ---------------------------------------------------------------- Verim
else:
    render_efficiency(C)
