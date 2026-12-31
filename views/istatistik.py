"""📊 İstatistik: üstte Takım | Oyuncu düğmesi, altında bölüm seçimi. Telefona göre sade ve sıralanabilir."""
from __future__ import annotations

import streamlit as st

from fpldraft.mobile import css
from fpldraft.stats_player import render_player
from fpldraft.stats_team import fresh_context, render_team
from fpldraft.ui import ctx

C = fresh_context(ctx())
css()
kind = st.segmented_control("Tür", ["Takım", "Oyuncu"], default="Takım", key="stat_kind", required=True,
                            label_visibility="collapsed", width="stretch")
if kind == "Takım":
    render_team(C)
else:
    render_player(C)
