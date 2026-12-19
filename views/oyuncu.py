"""⭐ Oyuncu istatistikleri: mevkiler, boştaki oyuncular, oyuncu karşılaştırma, xG sapması."""
from __future__ import annotations

from typing import Any

import streamlit as st

from fpldraft.analysis_view import render_player_compare, render_position, render_xg
from fpldraft.api import DraftAPIError
from fpldraft.insights import free_agents, owner_map
from fpldraft.ui import ctx, load_element_status, load_live_bundle, table

C = ctx()
league_id, event, entry_pairs, bootstrap = C["league_id"], C["event"], C["entry_pairs"], C["bootstrap"]

SECTIONS = ["🧤 Kaleci", "🛡️ Defans", "🎯 Orta saha", "⚡ Forvet", "🛒 Boştakiler", "🔬 Karşılaştır", "📈 xG sapması"]
section = st.segmented_control("Bölüm", SECTIONS, default=SECTIONS[0], key="player_section", label_visibility="collapsed") or SECTIONS[0]
st.caption("Değerler oyuncuların bütün sezonudur; 'Sahibi' güncel kadroyu gösterir.")

POS_BY_SECTION = {SECTIONS[0]: "GKP", SECTIONS[1]: "DEF", SECTIONS[2]: "MID", SECTIONS[3]: "FWD"}

if section in POS_BY_SECTION:
    render_position(C, POS_BY_SECTION[section])

elif section == SECTIONS[4]:
    owners: dict[int, Any] | None
    try:
        owners = owner_map(load_element_status(league_id)) or None
    except DraftAPIError:
        owners = None
    try:
        fallback_owned = load_live_bundle(league_id, event, entry_pairs).get("owned", [])
    except DraftAPIError:
        fallback_owned = []
    fa = free_agents(bootstrap, owners, fallback_owned)
    if owners is None:
        st.caption("Sahiplik listesi alınamadı; bu GW'deki kadrolar üzerinden hesaplandı.")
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
        view_fa = view_fa.sort_values([sort_by, "Toplam puan"], ascending=False).head(40)
        table(view_fa, hide_index=True, max_rows=15, key="fa_all")
        st.caption("Waiver öncesi bakmak için: form = FPL'in son 30 gün maç başı ortalaması. Durum ve haber FPL verisinden gelir.")

elif section == SECTIONS[5]:
    render_player_compare(C)

else:
    render_xg(C)
