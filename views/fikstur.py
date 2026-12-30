"""📅 Fikstür: hafta hafta H2H maç kartları. Takım adına dokununca o takımın kadrosu sahada açılır."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from fpldraft.analytics import entry_api_id, entry_name, h2h_results
from fpldraft.api import DraftAPIError
from fpldraft.ui import counts_html, ctx, esc, load_live_bundle, load_squad_bundle, render_squad, score_html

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
    st.session_state["fx_open"] = {}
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

# ---------------------------------------------------------- maç verisi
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

# Açık kadro: {gw: (entry_1, entry_2, side) | None}. İlk açılışta senin maçında senin kadron açık gelir.
open_map: dict = st.session_state.setdefault("fx_open", {})
if selected_gw not in open_map:
    mine_row = next((m for _, m in rows if my_le in (int(m["entry_1"]), int(m["entry_2"]))), None)
    open_map[selected_gw] = (
        (int(mine_row["entry_1"]), int(mine_row["entry_2"]), 1 if int(mine_row["entry_1"]) == my_le else 2)
        if mine_row is not None else None
    )


def _toggle(gw: int, e1: int, e2: int, side: int) -> None:
    current = st.session_state["fx_open"].get(gw)
    st.session_state["fx_open"][gw] = None if current == (e1, e2, side) else (e1, e2, side)


match_entry_ids = sorted(set(h2h_frame["entry_1"]) | set(h2h_frame["entry_2"]))
match_pairs = tuple((e, entry_api_id(entries[e])) for e in match_entry_ids if e in entries)
try:
    match_squads = load_squad_bundle(match_pairs, selected_gw)
except DraftAPIError as exc:
    st.warning(f"Kadrolar alınamadı: {exc}")
    match_squads = None

st.caption("Kadroyu görmek için takım adına dokun."
           + (" Canlı skor, maç sürerken oynamayan oyuncuların yerine yedekleri sayar (tahmini)." if selected_gw == event else ""))
for _, match in rows:
    e1, e2 = int(match["entry_1"]), int(match["entry_2"])
    mine = my_le in (e1, e2)
    opened = open_map.get(selected_gw)
    open_side = opened[2] if opened and opened[:2] == (e1, e2) else None
    name1 = entry_name(entries.get(e1, {"id": e1}))
    name2 = entry_name(entries.get(e2, {"id": e2}))
    card = st.container(key=f"mc_{'mine_' if mine else ''}{selected_gw}_{e1}_{e2}")
    card.markdown(
        f'<div class="pdb-mst"><span>{"Senin maçın" if mine else "&nbsp;"}</span><span>{esc(match.get("Durum", "") or "")}</span></div>',
        unsafe_allow_html=True,
    )
    # Ad | skor | ad — iki ad eşit genişlikte; adlar düz yazı, dokununca kadro açılır.
    row = card.container(horizontal=True, wrap=False, vertical_alignment="center", gap="small", key=f"mcr_{selected_gw}_{e1}_{e2}")
    row.button(
        name1, key=f"fx_{selected_gw}_{e1}_{e2}_1{'_on' if open_side == 1 else ''}", width="stretch", type="tertiary",
        on_click=_toggle, args=(selected_gw, e1, e2, 1), disabled=match_squads is None,
    )
    row.markdown(f'<div class="pdb-msc">{esc(match["Skor"])}</div>', unsafe_allow_html=True, width="content")
    row.button(
        name2, key=f"fx_{selected_gw}_{e1}_{e2}_2{'_on' if open_side == 2 else ''}", width="stretch", type="tertiary",
        on_click=_toggle, args=(selected_gw, e1, e2, 2), disabled=match_squads is None,
    )
    if selected_gw == event and not bool(match.get("finished")):
        live_counts = initial_live.get("counts", {})
        c1, c2 = live_counts.get(e1), live_counts.get(e2)
        if c1 or c2:
            card.markdown(
                '<div class="pdb-cntrow">' + (counts_html(c1) or "<div></div>") + '<div class="gap"></div>'
                + (counts_html(c2) or "<div></div>") + "</div>",
                unsafe_allow_html=True,
            )
    if open_side and match_squads is not None:
        shown = e1 if open_side == 1 else e2
        recorded_points = (
            int(match[f"points_{open_side}"])
            if (selected_gw != event or bool(match["finished"])) and pd.notna(match[f"points_{open_side}"])
            else None
        )
        with card:
            render_squad(shown, entry_name(entries.get(shown, {"id": shown})), match_squads, recorded_points, show_title=False)
