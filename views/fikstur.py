"""📅 Fikstür: hafta hafta H2H maç kartları; karta tıklayınca iki kadro sahada (puan detayıyla)."""
from __future__ import annotations

import streamlit as st

from fpldraft.analytics import entry_api_id, entry_name, h2h_results
from fpldraft.api import DraftAPIError
from fpldraft.ui import ctx, esc, load_live_bundle, load_squad_bundle, render_squad, score_html

C = ctx()
league_id, event, entry_pairs = C["league_id"], C["event"], C["entry_pairs"]
entries, details = C["entries"], C["details"]
my_le = C["my_league_entry_id"]

all_match_gws = sorted(
    {
        int(row.get("event") or row.get("event_id") or row.get("gameweek"))
        for row in (details.get("matches") or details.get("league_matches") or [])
        if isinstance(row, dict) and (row.get("event") or row.get("event_id") or row.get("gameweek"))
    }
)
gw_options = sorted(set(all_match_gws) | {event})

# ---------------------------------------------------------- hafta seçici ‹ GW ›
if st.session_state.get("fx_league") != league_id or st.session_state.get("fx_gw") not in gw_options:
    st.session_state["fx_gw"] = event if event in gw_options else gw_options[-1]
    st.session_state["fx_league"] = league_id
idx = gw_options.index(st.session_state["fx_gw"])

selected_gw = int(st.session_state["fx_gw"])
label = "canlı" if selected_gw == event else ("bitti" if selected_gw < event else "gelecek")
bar = st.container(horizontal=True, wrap=False, horizontal_alignment="center", vertical_alignment="center", gap="small")
if bar.button("‹", key="fx_prev", disabled=idx == 0, help="Önceki hafta"):
    st.session_state["fx_gw"] = gw_options[idx - 1]
    st.rerun()
bar.markdown(f'<div class="pdb-gw">GW {selected_gw} · {label}</div>', unsafe_allow_html=True, width="content")
if bar.button("›", key="fx_next", disabled=idx == len(gw_options) - 1, help="Sonraki hafta"):
    st.session_state["fx_gw"] = gw_options[idx + 1]
    st.rerun()
if bar.button("Bu hafta", key="fx_now", disabled=selected_gw == event):
    st.session_state["fx_gw"] = event
    st.rerun()

# ---------------------------------------------------------- maç kartları
try:
    initial_live = load_live_bundle(league_id, event, entry_pairs)
    h2h_frame = h2h_results(details, selected_gw, initial_live["scores"] if selected_gw == event else None)
except DraftAPIError as exc:
    st.warning(f"Canlı skor eklenemedi: {exc}")
    st.stop()

if h2h_frame.empty:
    st.info(f"GW {selected_gw} için H2H eşleşmesi bulunamadı.")
    st.stop()

rows = list(h2h_frame.iterrows())
rows.sort(key=lambda r: 0 if my_le in (int(r[1]["entry_1"]), int(r[1]["entry_2"])) else 1)

if selected_gw > event:
    st.caption("Gelecek haftanın eşleşmeleri. Kadrolar ve puanlar hafta başlayınca görünür.")
    for _, m in rows:
        side = 1 if int(m["entry_1"]) == my_le else (2 if int(m["entry_2"]) == my_le else None)
        st.markdown(
            f'<div class="pdb-mc{" mine" if side else ""}"><div class="st"><span>GW {selected_gw}</span><span>—</span></div>'
            + score_html(m["Ev"], m["Deplasman"], "vs", side) + "</div>",
            unsafe_allow_html=True,
        )
    st.stop()

match_entry_ids = sorted(set(h2h_frame["entry_1"]) | set(h2h_frame["entry_2"]))
match_pairs = tuple((e, entry_api_id(entries[e])) for e in match_entry_ids if e in entries)
try:
    match_squads = load_squad_bundle(match_pairs, selected_gw)
except DraftAPIError as exc:
    st.warning(f"Kadrolar alınamadı: {exc}")
    match_squads = None

for _, match in rows:
    e1, e2 = int(match["entry_1"]), int(match["entry_2"])
    side = 1 if e1 == my_le else (2 if e2 == my_le else None)
    status = esc(match.get("Durum", "") or "")
    st.markdown(
        f'<div class="pdb-mc{" mine" if side else ""}"><div class="st"><span>{"⭐ Senin maçın" if side else ""}</span>'
        f"<span>{status}</span></div>" + score_html(match["Ev"], match["Deplasman"], match["Skor"], side) + "</div>",
        unsafe_allow_html=True,
    )
    if match_squads is None:
        continue
    with st.expander("Sahada gör", expanded=bool(side)):
        columns = st.columns(2)
        for column, s in zip(columns, (1, 2), strict=True):
            match_entry_id = int(match[f"entry_{s}"])
            recorded_points = (
                int(match[f"points_{s}"]) if selected_gw != event or bool(match["finished"]) else None
            )
            with column:
                render_squad(
                    match_entry_id,
                    entry_name(entries.get(match_entry_id, {"id": match_entry_id})),
                    match_squads,
                    recorded_points,
                )
