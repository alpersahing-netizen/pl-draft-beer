"""🏆 Puan durumu: canlı lig tablosu + bu haftanın canlı H2H'si (60 sn'de bir yenilenir)."""
from __future__ import annotations

from datetime import datetime

import pandas as pd
import streamlit as st

from fpldraft.analytics import entry_name, h2h_results, projected_h2h_table
from fpldraft.api import DraftAPIError
from fpldraft.scoring import effective_live_stats, player_indexes
from fpldraft.ui import ctx, esc, load_details, load_live_bundle, score_html, table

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
    done = lambda r: bool(r.get("finished") or r.get("finished_provisional"))
    playing = sum(bool(row.get("started")) and not done(row) for row in fixtures)
    finished = sum(done(row) for row in fixtures)

    st.markdown(
        f'<div class="small-note">{playing} maç oynanıyor · {finished} maç bitti</div>',
        unsafe_allow_html=True,
    )

    st.subheader("Puan durumu")
    if table_df.empty:
        st.warning("Puan durumu verisi boş.")
    else:
        # Bu haftanın sonucu (G/B/M): tabloda o sütundaki sayı koyu yazılır.
        week: dict[int, str] = {}
        for _, m in h2h.iterrows():
            p1, p2 = m.get("points_1"), m.get("points_2")
            if p1 is None or p2 is None or pd.isna(p1) or pd.isna(p2) or (p1 == 0 and p2 == 0):
                continue
            e1, e2 = int(m["entry_1"]), int(m["entry_2"])
            week[e1], week[e2] = ("G", "M") if p1 > p2 else (("M", "G") if p2 > p1 else ("B", "B"))
        has_gbm = {"G", "B", "M"} <= set(table_df.columns)
        mode = st.segmented_control("Görünüm", ["Sade", "Detaylı"], default="Sade", key="pd_mode",
                                    label_visibility="collapsed") or "Sade"
        if mode == "Sade":
            head = "<tr><th>#</th><th class='l'>Takım</th>" + ("<th>G</th><th>B</th><th>M</th>" if has_gbm else "") + "<th>GW</th><th>P</th></tr>"
            body = []
            for _, r in table_df.iterrows():
                e = int(r["entry_id"])
                res = week.get(e)
                cells = ""
                if has_gbm:
                    cells = "".join(
                        ('<td class="wk">' if res == k else "<td>") + f"{int(r[k])}</td>" for k in ("G", "B", "M")
                    )
                gw_pts = r.get("Canlı GW")
                gw_txt = "" if gw_pts is None or pd.isna(gw_pts) else str(int(gw_pts))
                row_cls = ' class="me"' if e == my_le else ""
                body.append(
                    f"<tr{row_cls}><td>{int(r['#'])}</td><td class='l'>{esc(r['Takım'])}</td>{cells}"
                    f"<td>{gw_txt}</td><td class='p'>{int(r['TP'])}</td></tr>"
                )
            st.markdown(
                "<style>.pd-t{width:100%;border-collapse:collapse;font-size:.88rem;font-variant-numeric:tabular-nums}"
                ".pd-t th,.pd-t td{padding:.32rem .3rem;text-align:center;border-bottom:1px solid rgba(127,127,127,.18)}"
                ".pd-t th{font-size:.72rem;opacity:.6;font-weight:600}"
                ".pd-t .l{text-align:left;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:46vw}"
                ".pd-t td{opacity:.75}.pd-t td.wk{font-weight:900;opacity:1}.pd-t td.p{font-weight:800;opacity:1}"
                ".pd-t tr.me td.l{font-weight:800;opacity:1}</style>"
                f"<table class='pd-t'>{head}{''.join(body)}</table>",
                unsafe_allow_html=True,
            )
            st.caption(f"Koyu G/B/M: GW {int(event)} sonucu · GW: bu haftanın puanı · P: lig puanı")
        else:
            # Detaylı: sütun başlığına dokununca büyükten küçüğe / küçükten büyüğe sıralanır.
            det = table_df.copy()
            det["Bu hafta"] = det["entry_id"].map(lambda e: week.get(int(e), ""))
            det["Fark"] = det["PF"] - det["PA"]
            det["Ort."] = (det["PF"] / det["O"].where(det["O"] > 0)).round(1)
            det["Kalan"] = det["entry_id"].map(lambda e: _remaining(bundle["left"].get(int(e))))
            cols = ["#", "Takım", "O", "G", "B", "M", "Bu hafta", "Canlı GW", "TP", "PF", "PA", "Fark", "Ort.", "Kalan"]
            det = det[[c for c in cols if c in det.columns]]
            colors = {"G": "rgba(0,168,107,.30)", "B": "rgba(250,204,21,.30)", "M": "rgba(225,29,72,.28)"}

            def _style(row: pd.Series) -> list[str]:
                mine_row = int(table_df.loc[row.name, "entry_id"]) == my_le
                return [
                    (f"background-color: {colors[row['Bu hafta']]}" if c == "Bu hafta" and row["Bu hafta"] in colors
                     else ("background-color: rgba(0,168,107,.12)" if mine_row else ""))
                    for c in row.index
                ]

            table(
                det.style.apply(_style, axis=1),
                hide_index=True,
                column_config={
                    "#": st.column_config.NumberColumn("#", width="small"),
                    "O": st.column_config.NumberColumn("O", help="Oynanan maç"),
                    "Bu hafta": st.column_config.TextColumn("Hafta", help=f"GW {int(event)} sonucu (G/B/M)"),
                    "Canlı GW": st.column_config.NumberColumn("GW", help="Bu haftanın puanı"),
                    "TP": st.column_config.NumberColumn("P", help="Lig puanı"),
                    "PF": st.column_config.NumberColumn("PF", help="Atılan toplam puan"),
                    "PA": st.column_config.NumberColumn("PA", help="Yenen toplam puan"),
                    "Fark": st.column_config.NumberColumn("Fark", help="PF − PA"),
                    "Ort.": st.column_config.NumberColumn("Ort.", help="Maç başına puan", format="%.1f"),
                    "Kalan": st.column_config.NumberColumn("Kalan", help="Maçı bitmemiş ilk 11 oyuncusu"),
                },
            )
            st.caption("Sıralamak için sütun başlığına dokun: bir kez büyükten küçüğe/küçükten büyüğe, tekrar dokununca ters. "
                       "Yeşil satır: senin takımın.")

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
            cols[i % 2].markdown(
                f'<div class="pdb-mc{" mine" if side else ""}">' + score_html(m["Ev"], m["Deplasman"], m["Skor"], side) + "</div>",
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