"""📅 Fikstür: hafta hafta H2H maçları. Telefonda tüm maçlar kaydırmadan sığsın diye her maç tek satır.

Takım adına dokununca o takımın kadrosu maçın altında açılır; tekrar dokununca kapanır.
"""
from __future__ import annotations

import pandas as pd
import streamlit as st

from fpldraft.analytics import entry_api_id, entry_name, h2h_results
from fpldraft.api import DraftAPIError
from fpldraft.ui import ctx, esc, load_live_bundle, load_squad_bundle, render_squad, score_html

C = ctx()
league_id, event, entry_pairs = C["league_id"], C["event"], C["entry_pairs"]
entries, details = C["entries"], C["details"]
my_le = C["my_league_entry_id"]

# Bu sayfaya özel sıkı düzen (ui.py'deki genel stilin üstüne yazar).
st.markdown("""<style>
.st-key-fx_list{gap:.3rem !important}
[class*="st-key-mc_"]{box-sizing:border-box !important;border:1px solid rgba(127,127,127,.25) !important;border-radius:10px !important;
padding:2px 10px !important;gap:0 !important;margin:0 !important;box-shadow:none !important}
[class*="st-key-mc_mine_"]{border-color:#00a86b !important}
[class*="st-key-mc_"] [data-testid="stMarkdown"],[class*="st-key-mc_"] [data-testid="stMarkdown"] > div,
[class*="st-key-mc_"] [data-testid="stMarkdownContainer"]{margin:0 !important}
[class*="st-key-mcr_"]{display:grid !important;grid-template-columns:minmax(0,1fr) 4rem minmax(0,1fr) !important;align-items:center;gap:.3rem !important}
[class*="st-key-mcr_"] > div{width:auto !important;min-width:0 !important;max-width:none !important}
[class*="st-key-mcr_"] button{width:100% !important;min-height:2.1rem !important;padding:0 .1rem !important;border:none !important;background:transparent !important}
[class*="st-key-mcr_"] button > div,[class*="st-key-mcr_"] button span{width:100%;min-width:0}
[class*="st-key-mcr_"] button p{font-weight:700;font-size:.92rem;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
[class*="st-key-fx_"][class*="_on"] button p{color:#00a86b !important;text-decoration:underline;text-underline-offset:3px}
.pdb-msc{font-size:1.2rem;font-weight:900;font-variant-numeric:tabular-nums;white-space:nowrap;text-align:center}
.fx-cnt{display:grid;grid-template-columns:minmax(0,1fr) 4rem minmax(0,1fr);gap:.3rem;font-size:.68rem;opacity:.65;
line-height:1.2;margin:-.15rem 0 .2rem;text-align:center}
/* saha: tüm oyuncu kutuları aynı boyutta (5 kişilik sıraya göre), telefonda da */
.fpl-row,.fpl-bench{justify-content:space-evenly !important}
.fpl-p{flex:0 0 calc((100% - 10px) / 5) !important;width:calc((100% - 10px) / 5) !important;max-width:92px !important;min-width:0 !important}
@media (max-width:640px){
[class*="st-key-mcr_"],.fx-cnt{grid-template-columns:minmax(0,1fr) 3.3rem minmax(0,1fr) !important}
[class*="st-key-mcr_"] button p{font-size:.8rem}.pdb-msc{font-size:1rem}.fx-cnt{font-size:.62rem}
[class*="st-key-mcr_"] button{min-height:1.9rem !important}}
</style>""", unsafe_allow_html=True)

all_match_gws = sorted(
    {
        int(row.get("event") or row.get("event_id") or row.get("gameweek"))
        for row in (details.get("matches") or details.get("league_matches") or [])
        if isinstance(row, dict) and (row.get("event") or row.get("event_id") or row.get("gameweek"))
    }
)
gw_options = sorted(set(all_match_gws) | {event})

if st.session_state.get("fx_league") != league_id or st.session_state.get("fx_gw") not in gw_options:
    st.session_state["fx_gw"] = event if event in gw_options else gw_options[-1]
    st.session_state["fx_league"] = league_id
    st.session_state["fx_open"] = {}
idx = gw_options.index(st.session_state["fx_gw"])
selected_gw = int(st.session_state["fx_gw"])

# ---------------------------------------------------------- maç verisi
try:
    initial_live = load_live_bundle(league_id, event, entry_pairs)
    h2h_frame = h2h_results(details, selected_gw, initial_live["scores"] if selected_gw == event else None)
except DraftAPIError as exc:
    st.warning(f"Canlı skor eklenemedi: {exc}")
    st.stop()


def _pl_state(fixtures: list) -> str:
    """Premier Lig maçlarına göre haftanın durumu: bitti / canlı / başlamadı."""
    fixtures = [f for f in fixtures or [] if isinstance(f, dict)]
    if not fixtures or not any(f.get("started") for f in fixtures):
        return "başlamadı"
    if all(f.get("finished") or f.get("finished_provisional") for f in fixtures):
        return "bitti"
    return "canlı"


if selected_gw == event:
    label = _pl_state(initial_live.get("fixtures"))
else:
    label = "bitti" if selected_gw < event else "gelecek"

# ---------------------------------------------------------- hafta seçici ‹ GW ›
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

if h2h_frame.empty:
    st.info(f"GW {selected_gw} için H2H eşleşmesi bulunamadı.")
    st.stop()

rows = list(h2h_frame.iterrows())
rows.sort(key=lambda r: 0 if my_le in (int(r[1]["entry_1"]), int(r[1]["entry_2"])) else 1)

if selected_gw > event:
    for _, m in rows:
        side = 1 if int(m["entry_1"]) == my_le else (2 if int(m["entry_2"]) == my_le else None)
        st.markdown(f'<div class="pdb-mc{" mine" if side else ""}">' + score_html(m["Ev"], m["Deplasman"], "vs", side) + "</div>",
                    unsafe_allow_html=True)
    st.stop()

open_map: dict = st.session_state.setdefault("fx_open", {})
open_map.setdefault(selected_gw, None)  # liste kapalı açılır: önce bütün maçlar görünsün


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


def _left(counts: dict | None) -> str:
    """Sadece kalanlar: '2 oynuyor · 3 oynayacak'. Herkes bitirdiyse boş."""
    if not counts:
        return ""
    parts = []
    if counts.get("playing"):
        parts.append(f'{counts["playing"]} oynuyor')
    if counts.get("to_play"):
        parts.append(f'{counts["to_play"]} oynayacak')
    return " · ".join(parts)


live_counts = initial_live.get("counts", {}) if selected_gw == event and label != "bitti" else {}
listing = st.container(key="fx_list")
for _, match in rows:
    e1, e2 = int(match["entry_1"]), int(match["entry_2"])
    mine = my_le in (e1, e2)
    opened = open_map.get(selected_gw)
    open_side = opened[2] if opened and opened[:2] == (e1, e2) else None
    name1 = entry_name(entries.get(e1, {"id": e1}))
    name2 = entry_name(entries.get(e2, {"id": e2}))
    card = listing.container(key=f"mc_{'mine_' if mine else ''}{selected_gw}_{e1}_{e2}")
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
    t1, t2 = _left(live_counts.get(e1)), _left(live_counts.get(e2))
    if t1 or t2:
        card.markdown(f'<div class="fx-cnt"><span>{esc(t1)}</span><span></span><span>{esc(t2)}</span></div>',
                      unsafe_allow_html=True)
    if open_side and match_squads is not None:
        shown = e1 if open_side == 1 else e2
        recorded_points = (
            int(match[f"points_{open_side}"])
            if (selected_gw != event or label == "bitti" or bool(match["finished"])) and pd.notna(match[f"points_{open_side}"])
            else None
        )
        with card:
            render_squad(shown, entry_name(entries.get(shown, {"id": shown})), match_squads, recorded_points, show_title=False)

st.caption("Kadroyu görmek için takım adına dokun.")
