"""Telefona uygun sade görünüm yardımcıları: dar tablo, sıralama seçici, kart ızgarası, grafik stili."""
from __future__ import annotations

import html
import math
from typing import Any, Iterable

import pandas as pd
import streamlit as st

CSS = """<style>
.mt{width:100%;border-collapse:collapse;font-size:.86rem;font-variant-numeric:tabular-nums;margin:.2rem 0 .3rem}
.mt th,.mt td{padding:.36rem .3rem;text-align:right;border-bottom:1px solid rgba(127,127,127,.18);white-space:nowrap;vertical-align:middle}
.mt th{font-size:.66rem;opacity:.6;font-weight:600}
.mt .n{text-align:left;white-space:normal;max-width:0;width:100%}
.mt .n b{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-weight:600}
.mt .n small{display:block;opacity:.6;font-size:.7rem;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.mt .k{opacity:.5;text-align:left;width:1.3rem;padding-right:.1rem}
.mt td.s{font-weight:800}
.mt td.f{opacity:.7}
.mt tr.me .n b{color:#00a86b;font-weight:800}
.kgrid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:.45rem;margin:.3rem 0 .7rem}
@media (min-width:900px){.kgrid{grid-template-columns:repeat(4,minmax(0,1fr))}}
.kc{border:1px solid rgba(127,127,127,.25);border-radius:12px;padding:.5rem .65rem;min-width:0}
.kc .h{font-size:.64rem;opacity:.65;text-transform:uppercase;letter-spacing:.04em;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.kc .b{font-weight:800;font-size:.95rem;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;margin:.1rem 0}
.kc .d{font-size:.74rem;opacity:.75;overflow:hidden;text-overflow:ellipsis}
.chip{display:inline-block;width:1.1rem;height:1.1rem;line-height:1.1rem;border-radius:4px;font-size:.6rem;font-weight:800;text-align:center;margin-left:2px;color:#fff}
.chip.G{background:#00a86b}.chip.B{background:#c9a227}.chip.M{background:#e11d48}
.mnote{font-size:.72rem;opacity:.6;margin:.1rem 0 .7rem;line-height:1.35}
.msec{font-weight:800;font-size:1rem;margin:.9rem 0 .2rem}
</style>"""


def css() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


def fmt(value: Any) -> str:
    """Sade sayı: tam sayıysa ondalıksız, değilse 1 basamak."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return html.escape(str(value if value is not None else ""))
    if not math.isfinite(v):
        return "—"
    return f"{int(round(v))}" if abs(v - round(v)) < 1e-9 else f"{v:.1f}"


def section(title: str) -> None:
    st.markdown(f'<div class="msec">{html.escape(title)}</div>', unsafe_allow_html=True)


def note(text: str) -> None:
    st.markdown(f'<div class="mnote">{html.escape(text)}</div>', unsafe_allow_html=True)


def sorter(options: list[str], key: str, default: int = 0, ascending: bool = False) -> tuple[str, bool]:
    """'Sırala: [metrik ▾]  [↓ | ↑]' — dar ekranda tek satır."""
    row = st.container(horizontal=True, vertical_alignment="bottom", gap="small")
    label = row.selectbox("Sırala", options, index=min(default, len(options) - 1), key=f"{key}_by")
    direction = row.segmented_control(
        "Yön", ["↓", "↑"], default="↑" if ascending else "↓", key=f"{key}_dir", required=True,
        label_visibility="hidden", help="↓ büyükten küçüğe · ↑ küçükten büyüğe",
    )
    return label, direction == "↑"


def list_table(
    df: pd.DataFrame,
    name: str,
    cols: list[tuple[str, str]],
    *,
    sort: str | None = None,
    sub: str | None = None,
    me: Any = None,
    me_field: str | None = None,
    limit: int | None = None,
    key: str | None = None,
    rank: bool = True,
    extra_html: dict[str, Any] | None = None,
) -> None:
    """Az sütunlu, kaydırmasız HTML tablo. Ad sütunu esner (uzun ad '…' ile kısalır), altında küçük alt satır olabilir.

    cols: [(başlık, alan)]. sort alanı koyu yazılır. extra_html: {alan: fonksiyon(satır)->html} hazır HTML hücreleri.
    """
    if df.empty:
        st.info("Gösterilecek veri yok.")
        return
    n = len(df)
    long_list = bool(limit and n > limit and key)
    if long_list and not st.session_state.get(f"{key}_all", False):
        df = df.head(limit)
    me_field = me_field or name
    head = ("<th class='k'>#</th>" if rank else "") + f"<th class='n'>{''}</th>" + "".join(
        f"<th>{html.escape(lab)}</th>" for lab, _ in cols
    )
    body = []
    for i, (_, r) in enumerate(df.iterrows(), start=1):
        cells = []
        for _lab, field in cols:
            if extra_html and field in extra_html:
                val = extra_html[field](r)
            else:
                val = fmt(r.get(field))
            cls = "s" if field == sort else ("f" if sort else "")
            cells.append(f"<td class='{cls}'>{val}</td>")
        subtxt = f"<small>{html.escape(str(r.get(sub, '') or ''))}</small>" if sub else ""
        mine = me is not None and r.get(me_field) == me
        body.append(
            f"<tr{' class=\"me\"' if mine else ''}>" + (f"<td class='k'>{i}</td>" if rank else "")
            + f"<td class='n'><b>{html.escape(str(r.get(name, '')))}</b>{subtxt}</td>" + "".join(cells) + "</tr>"
        )
    st.markdown(f"<table class='mt'><tr>{head}</tr>{''.join(body)}</table>", unsafe_allow_html=True)
    if long_list:
        st.toggle(f"Tümünü göster ({n})", value=False, key=f"{key}_all")


def cards(items: Iterable[tuple[str, str, str]]) -> None:
    """[(başlık, büyük yazı, detay)] → 2 sütunlu (geniş ekranda 4) kart ızgarası."""
    html_items = "".join(
        f'<div class="kc"><div class="h">{html.escape(str(h))}</div><div class="b">{html.escape(str(b))}</div>'
        f'<div class="d">{html.escape(str(d))}</div></div>'
        for h, b, d in items
    )
    if html_items:
        st.markdown(f'<div class="kgrid">{html_items}</div>', unsafe_allow_html=True)


def strip_icon(text: str) -> str:
    """'🚀 Sezonun en yüksek skoru' → 'Sezonun en yüksek skoru'."""
    parts = str(text).split(" ", 1)
    return parts[1] if len(parts) == 2 and not any(ch.isalnum() for ch in parts[0]) else str(text)


def chart(fig: Any, height: int = 340, legend: bool = True) -> None:
    """Telefona uygun grafik: küçük kenar boşluğu, altta yatay açıklama, araç çubuğu yok."""
    fig.update_layout(
        height=height, margin=dict(l=4, r=4, t=36, b=4), font=dict(size=11), title_font=dict(size=13),
        legend=dict(orientation="h", yanchor="top", y=-0.15, x=0, title_text="", font=dict(size=10)),
        showlegend=legend, paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
    )
    # açık ve koyu temada okunur nötr renkler
    fig.update_layout(font_color="#8a93a0", title_font_color="#8a93a0")
    fig.update_xaxes(gridcolor="rgba(127,127,127,.18)", zerolinecolor="rgba(127,127,127,.3)")
    fig.update_yaxes(gridcolor="rgba(127,127,127,.18)", zerolinecolor="rgba(127,127,127,.3)")
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
