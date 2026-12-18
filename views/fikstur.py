"""📅 Fikstür: GW bazlı H2H sonuçları, maç kadroları (saha + puan detayı)."""
from __future__ import annotations

import streamlit as st

from fpldraft.analytics import entry_api_id, entry_name, h2h_results
from fpldraft.api import DraftAPIError
from fpldraft.ui import ctx, load_live_bundle, load_squad_bundle, render_squad

C = ctx()
league_id, event, entry_pairs = C["league_id"], C["event"], C["entry_pairs"]
entries, details = C["entries"], C["details"]

st.subheader("GW bazlı H2H sonuçları")
all_match_gws = sorted(
    {
        int(row.get("event") or row.get("event_id") or row.get("gameweek"))
        for row in (details.get("matches") or details.get("league_matches") or [])
        if isinstance(row, dict) and (row.get("event") or row.get("event_id") or row.get("gameweek"))
    }
)
h2h_gw_options = sorted(set(all_match_gws) | {event})
if len(h2h_gw_options) > 1:
    selected_h2h_gw = st.select_slider("Gameweek", options=h2h_gw_options, value=event)
else:
    selected_h2h_gw = h2h_gw_options[0]
    st.caption(f"Gameweek: {selected_h2h_gw}")
try:
    initial_live = load_live_bundle(league_id, event, entry_pairs)
    h2h_frame = h2h_results(details, selected_h2h_gw, initial_live["scores"] if selected_h2h_gw == event else None)
    st.dataframe(h2h_frame[["Ev", "Skor", "Deplasman", "Durum"]] if not h2h_frame.empty else h2h_frame, hide_index=True, width="stretch")
    if not h2h_frame.empty:
        match_entry_ids = sorted(set(h2h_frame["entry_1"]) | set(h2h_frame["entry_2"]))
        match_pairs = tuple((entry_id, entry_api_id(entries[entry_id])) for entry_id in match_entry_ids if entry_id in entries)
        match_squads = load_squad_bundle(match_pairs, selected_h2h_gw)
        for _, match in h2h_frame.iterrows():
            with st.expander(f"{match['Ev']}  {match['Skor']}  {match['Deplasman']} · kadroları göster"):
                columns = st.columns(2)
                for column, side in zip(columns, (1, 2), strict=True):
                    match_entry_id = int(match[f"entry_{side}"])
                    recorded_points = (
                        int(match[f"points_{side}"])
                        if selected_h2h_gw != event or bool(match["finished"])
                        else None
                    )
                    with column:
                        render_squad(
                            match_entry_id,
                            entry_name(entries.get(match_entry_id, {"id": match_entry_id})),
                            match_squads,
                            recorded_points,
                        )
except DraftAPIError as exc:
    st.warning(f"Canlı skor eklenemedi: {exc}")

