"""🏆 Puan durumu: canlı lig tablosu + bu haftanın canlı H2H'si (60 sn'de bir yenilenir)."""
from __future__ import annotations

from datetime import datetime

import pandas as pd
import streamlit as st

from fpldraft.analytics import entry_name, h2h_results, projected_h2h_table
from fpldraft.api import DraftAPIError
from fpldraft.scoring import effective_live_stats, player_indexes
from fpldraft.ui import ctx, esc, left_text, load_details, load_live_bundle, score_html, table

C = ctx()
league_id, event, entry_pairs = C["league_id"], C["event"], C["entry_pairs"]
entries, entry_ids = C["entries"], C["entry_ids"]
my_le = C["my_league_entry_id"]


def _remaining(counts: dict | None) -> int:
    if not counts:
        return 0
    return int(counts.get("playing", 0)) + int(counts.get("to_play", 0))


def _live_win_prob(me: int, opp: int, me_left: int, opp_left: int) -> int:
    """Kaba canlı olasılık: fark ve kalan oyuncu sayısına göre (lojistik). Bitmiş maçta kesin sonuç."""
    import math

    diff = me - opp
    if me_left + opp_left == 0:
        return 100 if diff > 0 else (0 if diff < 0 else 50)
    spread = 4.5 * math.sqrt(me_left + opp_left)
    p = 1 / (1 + math.exp(-diff / max(spread, 1.0) * 1.7))
    return int(round(min(0.99, max(0.01, p)) * 100))


@st.fragment(run_every=60)
def render_live_section() -> None:
    try:
        bundle = load_live_bundle(league_id, event, entry_pairs)
    except DraftAPIError as exc:
        st.error(f"Canlı veri alınamadı: {exc}")
        return

    scores = bundle["scores"]
    table_df = projected_h2h_table(load_details(league_id), event, scores)
    h2h = h2h_results(load_details(league_id), event, scores)
    total_live = sum(scores.values())
    fixtures = bundle["fixtures"]
    playing = sum(bool(row.get("started")) and not bool(row.get("finished")) for row in fixtures)
    finished = sum(bool(row.get("finished")) for row in fixtures)

    # ------------------------------------------------ Senin maçın
    if not h2h.empty and {"entry_1", "entry_2"} <= set(h2h.columns):
        mine = h2h[(h2h["entry_1"] == my_le) | (h2h["entry_2"] == my_le)]
        if not mine.empty:
            m = mine.iloc[0]
            side = 1 if int(m["entry_1"]) == my_le else 2
            e1, e2 = int(m["entry_1"]), int(m["entry_2"])
            s1, s2 = int(scores.get(e1, 0)), int(scores.get(e2, 0))
            l1, l2 = _remaining(bundle["left"].get(e1)), _remaining(bundle["left"].get(e2))
            me_s, op_s, me_l, op_l = (s1, s2, l1, l2) if side == 1 else (s2, s1, l2, l1)
            prob = _live_win_prob(me_s, op_s, me_l, op_l)
            st.markdown(
                f'<div class="pdb-hero"><div class="pdb-k">Senin maçın · GW {int(event)}</div>'
                + score_html(m["Ev"], m["Deplasman"], f"{s1} – {s2}", side)
                + f'<div class="pdb-bar" aria-hidden="true"><i style="width:{prob}%"></i></div>'
                f'<div class="pdb-row2"><span>Kazanma olasılığın ~%{prob}</span>'
                f"<span>Kalan oyuncu: sen {me_l} · rakip {op_l}</span></div></div>",
                unsafe_allow_html=True,
            )
            st.page_link("views/fikstur.py", label="Kadroları sahada gör →", icon="📅")

    st.markdown(
        f'<div class="small-note">⚽ {playing} maç oynanıyor · ✅ {finished} maç bitti · ligde canlı toplam {total_live} puan</div>',
        unsafe_allow_html=True,
    )

    st.subheader("Puan durumu")
    if table_df.empty:
        st.warning("Puan durumu verisi boş.")
    else:
        if "entry_id" in table_df:
            table_df = table_df.assign(**{"Kalan": table_df["entry_id"].map(lambda e: left_text(bundle["left"].get(int(e))))})
            table_df = table_df.assign(**{"Takım": [("⭐ " if int(e) == my_le else "") + str(t) for e, t in zip(table_df["entry_id"], table_df["Takım"])]})
        if {"G", "B", "M"} <= set(table_df.columns):
            table_df = table_df.assign(**{"G-B-M": table_df["G"].astype(str) + "-" + table_df["B"].astype(str) + "-" + table_df["M"].astype(str)})
        more = st.toggle("Daha fazla sütun", value=False, key="pd_more")
        base_cols = ["#", "Takım", "G-B-M", "Canlı GW", "TP"]
        extra_cols = ["O", "PF", "PA", "Kalan"]
        visible = [c for c in base_cols + (extra_cols if more else []) if c in table_df]
        view = table_df[visible]

        def _hl(row):
            mine_row = str(row.get("Takım", "")).startswith("⭐ ")
            return ["background-color: rgba(0,168,107,.14); font-weight: 700" if mine_row else "" for _ in row]

        table(
            view.style.apply(_hl, axis=1),
            hide_index=True,
            column_config={
                "#": st.column_config.NumberColumn("#", width="small"),
                "Canlı GW": st.column_config.NumberColumn("Canlı", help="Bu haftanın canlı puanı (auto-sub ve geçici bonus dahil)"),
                "TP": st.column_config.NumberColumn("P", help="Lig puanı (canlı sonuca göre)"),
                "PF": st.column_config.NumberColumn("PF", help="Atılan toplam puan"),
                "PA": st.column_config.NumberColumn("PA", help="Yenen toplam puan"),
            },
        )
        st.caption("⭐ senin takımın · Kalan = maçı henüz bitmemiş ilk 11 oyuncusu.")

    st.subheader(f"GW {int(event)} maçları")
    if h2h.empty:
        st.info("Bu GW için H2H eşleşmesi bulunamadı.")
    else:
        rows = list(h2h.iterrows())
        rows.sort(key=lambda r: 0 if my_le in (int(r[1]["entry_1"]), int(r[1]["entry_2"])) else 1)
        cols = st.columns(2)
        for i, (_, m) in enumerate(rows):
            e1, e2 = int(m["entry_1"]), int(m["entry_2"])
            side = 1 if e1 == my_le else (2 if e2 == my_le else None)
            k1, k2 = _remaining(bundle["left"].get(e1)), _remaining(bundle["left"].get(e2))
            status = str(m.get("Durum", "")) or ""
            info = f"Kalan {k1} – {k2}" if (k1 or k2) else "Tüm oyuncular bitti"
            cols[i % 2].markdown(
                f'<div class="pdb-mc{" mine" if side else ""}"><div class="st"><span>{esc(info)}</span>'
                f"<span>{esc(status)}</span></div>" + score_html(m["Ev"], m["Deplasman"], m["Skor"], side) + "</div>",
                unsafe_allow_html=True,
            )
        st.caption("Kadroları görmek için Fikstür'de maçtaki takım adına dokun.")

    with st.expander("Canlı otomatik oyuncu değişiklikleri ve bonus ayrıntısı"):
        any_sub = False
        for entry_id in entry_ids:
            subs = bundle["substitutions"].get(entry_id, [])
            if subs:
                any_sub = True
                st.markdown(f"**{esc(entry_name(entries[entry_id]))}:** " + "; ".join(esc(s) for s in subs))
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
            table(bps_frame, hide_index=True, max_rows=10, key="pd_bps_all")
        st.caption("Canlı toplam, devam eden maçlarda BPS sırasından hesaplanan geçici 3/2/1 bonusu kullanır; resmî veri değiştikçe sonuç da değişir.")
        if bundle["errors"]:
            st.warning(f"{len(bundle['errors'])} takımın kadrosu alınamadı; o takımlar tabloda 0 görünebilir.")

    updated = datetime.fromisoformat(bundle["updated_at"]).astimezone()
    st.markdown(f'<div class="small-note">Son uygulama yenilemesi: {updated:%d.%m.%Y %H:%M:%S}</div>', unsafe_allow_html=True)


render_live_section()
