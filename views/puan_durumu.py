"""🏆 Puan durumu: canlı lig tablosu + bu haftanın canlı H2H'si (60 sn'de bir yenilenir)."""
from __future__ import annotations

from datetime import datetime

import pandas as pd
import streamlit as st

from fpldraft.analytics import entry_name, h2h_results, projected_h2h_table
from fpldraft.api import DraftAPIError
from fpldraft.scoring import effective_live_stats, player_indexes
from fpldraft.ui import ctx, left_text, load_details, load_live_bundle

C = ctx()
league_id, event, entry_pairs = C["league_id"], C["event"], C["entry_pairs"]
entries, entry_ids = C["entries"], C["entry_ids"]

@st.fragment(run_every=60)
def render_live_section() -> None:
    try:
        bundle = load_live_bundle(league_id, event, entry_pairs)
    except DraftAPIError as exc:
        st.error(f"Canlı veri alınamadı: {exc}")
        return
    scores = bundle["scores"]
    table = projected_h2h_table(load_details(league_id), event, scores)
    h2h = h2h_results(load_details(league_id), event, scores)

    total_live = sum(scores.values())
    fixtures = bundle["fixtures"]
    playing = sum(bool(row.get("started")) and not bool(row.get("finished")) for row in fixtures)
    finished = sum(bool(row.get("finished")) for row in fixtures)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Canlı toplam", total_live)
    c2.metric("Oynanan maç", playing)
    c3.metric("Biten maç", finished)
    c4.metric("Proj. bonuslu oyuncu", sum(bundle["provisional"].values()))

    st.subheader("Canlı puan durumu")
    if table.empty:
        st.warning("Puan durumu verisi boş.")
    else:
        if "entry_id" in table:
            table = table.assign(**{"Kalan oyuncu": table["entry_id"].map(lambda e: left_text(bundle["left"].get(int(e))))})
        visible = [column for column in ["#", "Takım", "O", "G", "B", "M", "TP", "PF", "PA", "Canlı GW", "Kalan oyuncu"] if column in table]
        st.dataframe(table[visible], hide_index=True, width="stretch")

    st.subheader(f"GW {event} H2H")
    if h2h.empty:
        st.info("Bu GW için H2H eşleşmesi bulunamadı.")
    else:
        h2h = h2h.assign(
            **{
                "Ev kalan": h2h["entry_1"].map(lambda e: left_text(bundle["left"].get(int(e)))),
                "Dep. kalan": h2h["entry_2"].map(lambda e: left_text(bundle["left"].get(int(e)))),
            }
        )
        st.dataframe(h2h[["Ev", "Ev kalan", "Skor", "Dep. kalan", "Deplasman", "Durum"]], hide_index=True, width="stretch")
        st.caption("Kalan = auto-sub sonrası ilk 11'de maçı henüz bitmemiş oyuncu sayısı.")

    with st.expander("Canlı otomatik oyuncu değişiklikleri ve bonus ayrıntısı"):
        any_sub = False
        for entry_id in entry_ids:
            subs = bundle["substitutions"].get(entry_id, [])
            if subs:
                any_sub = True
                st.markdown(f"**{entry_name(entries[entry_id])}:** " + "; ".join(subs))
        if not any_sub:
            st.caption("Şu anda kesinleşmiş otomatik oyuncu değişikliği yok.")

        live_stats = effective_live_stats(bundle["bootstrap"], bundle["live"], bundle["fixtures"])
        _, player_names = player_indexes(bundle["bootstrap"])
        bps_rows = [
            {
                "Oyuncu": player_names.get(element_id, str(element_id)),
                "BPS": values["bps"],
                "Geçici bonus": values["live_bonus"],
                "Resmî bonus": values["bonus"],
                "Canlı puan": values["points"],
            }
            for element_id, values in live_stats.items()
            if values["bps"] > 0 or values["live_bonus"] > 0
        ]
        if bps_rows:
            st.markdown("**Canlı BPS / bonus**")
            bps_frame = pd.DataFrame(bps_rows).sort_values(["Geçici bonus", "BPS"], ascending=False).head(30)
            st.dataframe(bps_frame, hide_index=True, width="stretch")
        st.caption("Canlı toplam, devam eden maçlarda BPS sırasından hesaplanan geçici 3/2/1 bonusu kullanır; resmî veri değiştikçe sonuç da değişir.")
        if bundle["errors"]:
            st.warning(f"{len(bundle['errors'])} takımın kadrosu alınamadı; o takımlar tabloda 0 görünebilir.")
    updated = datetime.fromisoformat(bundle["updated_at"]).astimezone()
    st.markdown(f'<div class="small-note">Son uygulama yenilemesi: {updated:%d.%m.%Y %H:%M:%S}</div>', unsafe_allow_html=True)


render_live_section()
