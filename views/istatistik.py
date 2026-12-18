"""📊 İstatistik: takım kadroları, takım karşılaştırma, lig içgörüleri, teknik analiz."""
from __future__ import annotations

from typing import Any

import pandas as pd
import plotly.express as px
import streamlit as st

from fpldraft.analysis_view import render_analysis
from fpldraft.analytics import (
    bench_points_from_picks,
    entry_api_id,
    entry_name,
    official_match_points,
    points_trend,
    transfer_efficiency,
)
from fpldraft.api import DraftAPIError
from fpldraft.insights import (
    finished_results,
    form_table,
    free_agents,
    gameweek_awards,
    luck_table,
    owner_map,
    rivalry,
    season_awards,
)
from fpldraft.ui import (
    ctx,
    load_comparison_data,
    load_element_status,
    load_live_bundle,
    load_squad_bundle,
    load_transactions,
    render_squad,
)
from fpldraft.ui import insight_card

C = ctx()
team_id, league_id, event = C["team_id"], C["league_id"], C["event"]
details, bootstrap, entries, entry_ids, entry_pairs = C["details"], C["bootstrap"], C["entries"], C["entry_ids"], C["entry_pairs"]
default_league_entry_id = C["my_league_entry_id"]
all_match_gws = sorted(
    {
        int(row.get("event") or row.get("event_id") or row.get("gameweek"))
        for row in (details.get("matches") or details.get("league_matches") or [])
        if isinstance(row, dict) and (row.get("event") or row.get("event_id") or row.get("gameweek"))
    }
)
try:
    initial_live = load_live_bundle(league_id, event, entry_pairs)
except DraftAPIError:
    initial_live = {"scores": {}, "owned": []}

# ---------------------------------------------------------- 4 içgörü kartı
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
        awards = season_awards(details)
        rec = next((a for a in awards if "yüksek skor" in str(a.get("Ödül", ""))), None)
        if rec:
            cards.append(insight_card("🚀", "Sezon rekoru", rec.get("Takım", ""), rec.get("Detay", "")))
    except Exception:
        pass
    return cards


_cards = _insight_cards()
if _cards:
    for i in range(0, len(_cards), 4):
        cols = st.columns(4)
        for col, html_card in zip(cols, _cards[i:i + 4]):
            col.markdown(html_card, unsafe_allow_html=True)
    st.write("")

SECTIONS = ["👥 Takım kadroları", "📈 Takım karşılaştırma", "💡 Lig içgörüleri", "🔬 Teknik analiz"]
section = st.segmented_control("Bölüm", SECTIONS, default=SECTIONS[0], key="stats_section", label_visibility="collapsed")
section = section or SECTIONS[0]

if section == SECTIONS[0]:
    squad_gw_options = sorted(set(all_match_gws) | {event})
    if len(squad_gw_options) > 1:
        selected_squad_gw = st.select_slider("Kadro Gameweek", options=squad_gw_options, value=event)
    else:
        selected_squad_gw = squad_gw_options[0]
        st.caption(f"Kadro Gameweek: {selected_squad_gw}")

    squad_team_ids = list(entry_ids)
    default_team_index = squad_team_ids.index(default_league_entry_id)
    selected_squad_team = st.selectbox(
        "Takım",
        options=squad_team_ids,
        index=default_team_index,
        format_func=lambda entry_id: entry_name(entries[entry_id]),
    )
    show_second_team = st.checkbox("İki takımı yan yana göster")
    selected_squad_ids = [selected_squad_team]
    if show_second_team:
        second_team_options = [entry_id for entry_id in squad_team_ids if entry_id != selected_squad_team]
        if second_team_options:
            second_squad_team = st.selectbox(
                "İkinci takım",
                options=second_team_options,
                format_func=lambda entry_id: entry_name(entries[entry_id]),
            )
            selected_squad_ids.append(second_squad_team)

    try:
        selected_squad_pairs = tuple((entry_id, entry_api_id(entries[entry_id])) for entry_id in selected_squad_ids)
        squad_bundle = load_squad_bundle(selected_squad_pairs, selected_squad_gw)
        squad_columns = st.columns(len(selected_squad_ids))
        for column, squad_entry_id in zip(squad_columns, selected_squad_ids, strict=True):
            with column:
                recorded_points = official_match_points(details, selected_squad_gw, squad_entry_id) if selected_squad_gw != event else None
                render_squad(squad_entry_id, entry_name(entries[squad_entry_id]), squad_bundle, recorded_points)
    except DraftAPIError as exc:
        st.warning(f"Kadro verisi alınamadı: {exc}")


elif section == SECTIONS[1]:
    options = {entry_name(row): entry_id for entry_id, row in entries.items()}
    default_names = [name for name, league_entry_id in options.items() if entry_api_id(entries[league_entry_id]) == team_id]
    for name in options:
        if len(default_names) >= 2:
            break
        if name not in default_names:
            default_names.append(name)
    selected_names = st.multiselect("Karşılaştırılacak takımlar (en fazla 4)", list(options), default=default_names, max_selections=4)
    selected_ids = tuple(options[name] for name in selected_names)

    if selected_ids:
        start_default = max(1, event - 7)
        if event > 1:
            gw_start, gw_end = st.slider("Analiz GW aralığı", min_value=1, max_value=event, value=(start_default, event))
        else:
            gw_start = gw_end = 1
            st.info("Analiz GW aralığı için henüz yalnızca GW 1 mevcut.")
        gameweeks = tuple(range(gw_start, gw_end + 1))
        with st.spinner("Karşılaştırma verileri hazırlanıyor…"):
            comparison_pairs = tuple((entry_id, entry_api_id(entries[entry_id])) for entry_id in selected_ids)
            comparison = load_comparison_data(comparison_pairs, gameweeks)

        live_scores_for_trend = initial_live.get("scores", {})
        trend = points_trend(details, live_scores_for_trend, event)
        trend = trend[trend["entry_id"].isin(selected_ids) & trend["GW"].between(gw_start, gw_end)] if not trend.empty else trend
        if not trend.empty:
            fig = px.line(trend, x="GW", y="Puan", color="Takım", markers=True, title="GW puan trendi")
            fig.update_layout(legend_title_text="", margin=dict(l=10, r=10, t=50, b=10), hovermode="x unified")
            st.plotly_chart(fig, width="stretch")
        else:
            st.info("Seçilen aralık için puan trendi bulunamadı.")

        bench_rows: list[dict[str, Any]] = []
        for entry_id in selected_ids:
            for gw in gameweeks:
                picks = comparison["picks"].get((entry_id, gw))
                points = comparison["event_points"].get(gw)
                if picks is None or points is None:
                    continue
                bench_rows.append(
                    {
                        "GW": gw,
                        "Takım": entry_name(entries[entry_id]),
                        "Bench puanı": bench_points_from_picks(picks, points),
                    }
                )
        bench_frame = pd.DataFrame(bench_rows)
        if not bench_frame.empty:
            fig = px.bar(bench_frame, x="GW", y="Bench puanı", color="Takım", barmode="group", title="Yedekte kalan puan")
            fig.update_layout(legend_title_text="", margin=dict(l=10, r=10, t=50, b=10))
            st.plotly_chart(fig, width="stretch")

        efficiency = transfer_efficiency(
            load_transactions(league_id), comparison["event_points"], entries, window=3
        )
        efficiency = efficiency[efficiency["entry_id"].isin(selected_ids)] if not efficiency.empty else efficiency
        if not efficiency.empty:
            fig = px.bar(
                efficiency,
                x="Takım",
                y="Net transfer puanı",
                color="Olumlu transfer %",
                color_continuous_scale="RdYlGn",
                text="Değerlendirilen işlem",
                title="Transfer verimi (işlemden sonraki 3 GW net puan)",
            )
            fig.update_layout(margin=dict(l=10, r=10, t=50, b=10), coloraxis_colorbar_title="Olumlu %")
            st.plotly_chart(fig, width="stretch")
            st.caption("Net transfer puanı = gelen oyuncunun işlem GW'sinden başlayan 3 GW puanı − giden oyuncunun aynı dönemdeki puanı. İlk draft seçimleri ve reddedilen işlemler hariçtir.")
    else:
        st.info("Grafikleri görmek için en az bir takım seçin.")


elif section == SECTIONS[2]:
    tab_luck, tab_form, tab_awards, tab_rival, tab_fa = st.tabs(
        ["🍀 Şans endeksi", "📈 Form", "🏆 Ödüller", "⚔️ Rekabet", "🛒 Boştaki oyuncular"]
    )

    with tab_luck:
        luck = luck_table(details)
        if luck.empty:
            st.info("Henüz biten H2H maçı yok.")
        else:
            st.dataframe(luck.drop(columns=["entry_id"]), hide_index=True, width="stretch")
            fig = px.bar(
                luck.sort_values("Şans"),
                x="Şans",
                y="Takım",
                orientation="h",
                color="Şans",
                color_continuous_scale="RdYlGn",
                color_continuous_midpoint=0,
                title="Şans endeksi (gerçek galibiyet − all-play beklenen galibiyet)",
            )
            fig.update_layout(margin=dict(l=10, r=10, t=50, b=10), coloraxis_showscale=False, height=max(320, 34 * len(luck)))
            st.plotly_chart(fig, width="stretch")
            st.caption(
                "All-play: her GW'de takımın ligdeki herkesle oynadığı varsayılır. Beklenen G = haftalık olarak geçtiği rakip oranlarının toplamı "
                "(beraberlik yarım). Şans pozitifse fikstür lehine işlemiş, negatifse iyi oynayıp kaybetmiş demektir."
            )

    with tab_form:
        form = form_table(details, last=5)
        if form.empty:
            st.info("Henüz biten H2H maçı yok.")
        else:
            st.dataframe(form, hide_index=True, width="stretch")
            st.caption("🟢 galibiyet · 🟡 beraberlik · 🔴 yenilgi. Form puanı son 5 maçta G=3, B=1. Seri: son maçlardan aynı sonucun tekrar sayısı.")
            results_all = finished_results(details)
            if not results_all.empty:
                cumulative = results_all.sort_values("GW").copy()
                cumulative["Lig puanı"] = cumulative["Sonuç"].map({"G": 3, "B": 1, "M": 0})
                cumulative["Kümülatif lig puanı"] = cumulative.groupby("entry_id")["Lig puanı"].cumsum()
                fig = px.line(cumulative, x="GW", y="Kümülatif lig puanı", color="Takım", markers=True, title="Sezon yarışı (kümülatif lig puanı)")
                fig.update_layout(legend_title_text="", margin=dict(l=10, r=10, t=50, b=10), hovermode="x unified")
                st.plotly_chart(fig, width="stretch")

    with tab_awards:
        season = season_awards(details)
        finished_gws = sorted(finished_results(details)["GW"].unique().tolist()) if season else []
        if not season:
            st.info("Henüz biten H2H maçı yok.")
        else:
            st.markdown("**Sezon rekorları**")
            st.dataframe(pd.DataFrame(season), hide_index=True, width="stretch")
            award_gw = finished_gws[-1]
            if len(finished_gws) > 1:
                award_gw = st.select_slider("Haftanın ödülleri · GW", options=finished_gws, value=finished_gws[-1])
            st.markdown(f"**GW{award_gw} ödülleri**")
            st.dataframe(pd.DataFrame(gameweek_awards(details, award_gw)), hide_index=True, width="stretch")

    with tab_rival:
        rival_ids = list(entry_ids)
        if len(rival_ids) < 2:
            st.info("Rekabet için en az iki takım gerekir.")
        else:
            my_index = rival_ids.index(default_league_entry_id) if default_league_entry_id in rival_ids else 0
            rc1, rc2 = st.columns(2)
            team_a = rc1.selectbox("Takım A", rival_ids, index=my_index, format_func=lambda e: entry_name(entries[e]), key="rival_a")
            others = [e for e in rival_ids if e != team_a]
            team_b = rc2.selectbox("Takım B", others, format_func=lambda e: entry_name(entries[e]), key="rival_b")
            history, summary = rivalry(details, team_a, team_b)
            m1, m2, m3, m4 = st.columns(4)
            m1.metric(f"{entry_name(entries[team_a])} G", summary["G"])
            m2.metric("Beraberlik", summary["B"])
            m3.metric(f"{entry_name(entries[team_b])} G", summary["M"])
            m4.metric("Toplam skor", f"{summary['Atılan']}–{summary['Yenen']}")
            if history.empty:
                st.caption("Bu sezon aralarında biten maç yok.")
            else:
                st.dataframe(
                    history.rename(columns={"Skor A": entry_name(entries[team_a]), "Skor B": entry_name(entries[team_b])}),
                    hide_index=True,
                    width="stretch",
                )
            # Aynı GW'lerde iki takımın puanları (rakipleri farklı olsa bile)
            all_res = finished_results(details)
            both = all_res[all_res["entry_id"].isin([team_a, team_b])]
            if not both.empty:
                fig = px.line(both, x="GW", y="Puan", color="Takım", markers=True, title="Aynı haftalarda puanlar")
                fig.update_layout(legend_title_text="", margin=dict(l=10, r=10, t=50, b=10), hovermode="x unified")
                st.plotly_chart(fig, width="stretch")

    with tab_fa:
        owners: dict[int, Any] | None = None
        try:
            owners = owner_map(load_element_status(league_id)) or None
        except DraftAPIError:
            owners = None
        fallback_owned = initial_live.get("owned", [])
        fa = free_agents(bootstrap, owners, fallback_owned)
        if owners is None:
            st.caption("Sahiplik listesi alınamadı; bu GW'deki 12 kadro üzerinden hesaplandı.")
        if fa.empty:
            st.info("Boşta oyuncu bulunamadı.")
        else:
            fc1, fc2, fc3 = st.columns([1, 1, 1])
            positions = fc1.multiselect("Mevki", ["GK", "DEF", "MID", "FWD"], default=["GK", "DEF", "MID", "FWD"])
            sort_by = fc2.selectbox("Sırala", ["Form", "Toplam puan", "Maç başı", "Son GW"])
            only_fit = fc3.checkbox("Sadece uygun olanlar", value=True)
            view_fa = fa[fa["Mevki"].isin(positions)]
            if only_fit:
                view_fa = view_fa[view_fa["Durum"] == "Uygun"]
            view_fa = view_fa.sort_values([sort_by, "Toplam puan"], ascending=False).head(25)
            st.dataframe(view_fa, hide_index=True, width="stretch")
            st.caption("Waiver öncesi bakmak için: form = FPL'in son 30 gün maç başı ortalaması. Durum ve haber FPL verisinden gelir.")


else:
    render_analysis(C)
