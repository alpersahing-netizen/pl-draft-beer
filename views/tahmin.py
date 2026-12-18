"""🔮 Tahmin: GW tahminleri, sezon simülasyonu, fikstür kolaylığı, oyuncu xP, model."""
from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pandas as pd
import plotly.express as px
import streamlit as st

from fpldraft.api import DraftAPI, DraftAPIError
from fpldraft.predict import (
    backtest,
    best_xi,
    blended_mu,
    club_fixture_table,
    club_names,
    club_strength,
    entry_label,
    league_frames,
    normalize_fixtures,
    player_projections,
    simulate_season,
    team_score_params,
    win_probability,
)
from fpldraft.ui import ctx, load_element_status


@st.cache_data(ttl=1800, show_spinner=False)
def load_fixtures(max_gw: int) -> tuple[list[dict[str, Any]], str]:
    """Önce klasik FPL fikstür listesi (tüm sezon + skorlar), olmazsa Draft event/live."""
    classic_base = os.getenv("FPL_CLASSIC_API_BASE", "https://fantasy.premierleague.com/api")
    try:
        rows = normalize_fixtures(DraftAPI(base_url=classic_base).get("fixtures/"))
        if rows:
            return rows, "FPL fikstür listesi"
    except DraftAPIError:
        pass
    api = DraftAPI()

    def one(gw: int) -> list[dict[str, Any]]:
        try:
            payload = api.get(f"event/{gw}/live", allow_404=True) or {}
            fx = payload.get("fixtures", []) if isinstance(payload, dict) else []
            for f in fx:
                if isinstance(f, dict):
                    f.setdefault("event", gw)
            return fx
        except DraftAPIError:
            return []

    with ThreadPoolExecutor(max_workers=6) as pool:
        chunks = list(pool.map(one, range(1, max_gw + 1)))
    return normalize_fixtures([f for c in chunks for f in c]), "Draft canlı veri (yedek)"


@st.cache_data(ttl=600, show_spinner=False)
def load_squads(entry_ids: tuple[int, ...], gw: int) -> dict[int, list[int]]:
    api = DraftAPI()

    def one(entry_id: int) -> tuple[int, list[int]]:
        for event in (gw, gw - 1):
            if event < 1:
                continue
            try:
                payload = api.get(f"entry/{entry_id}/event/{event}", allow_404=True)
            except DraftAPIError:
                payload = None
            picks = (payload or {}).get("picks", []) if isinstance(payload, dict) else []
            ids = [int(p["element"]) for p in picks if isinstance(p, dict) and p.get("element") is not None]
            if ids:
                return entry_id, ids
        return entry_id, []

    with ThreadPoolExecutor(max_workers=6) as pool:
        return dict(pool.map(one, entry_ids))


C = ctx()
bootstrap: dict[str, Any] = C["bootstrap"] or {}
game: dict[str, Any] = C["game"] or {}
details: dict[str, Any] = C["details"] or {}
league_id, my_entry = C["league_id"], C["team_id"]

st.caption("Sezon performansı + fikstür kolaylığı + kadro formu ile kurulan istatistiksel tahmin. Kesinlik değil, olasılık.")
o1, o2 = st.columns(2)
horizon = int(o1.slider("Kaç GW ileri bakılsın", 1, 8, 5))
n_sims = int(o2.select_slider("Simülasyon sayısı", options=[1000, 2500, 5000, 10000], value=5000))

current = int(game.get("current_event") or 1)
current_done = bool(game.get("current_event_finished"))
next_gw = int(game.get("next_event") or current + 1) if current_done else current
last_gw = 38
gws = list(range(next_gw, min(last_gw, next_gw + horizon - 1) + 1)) or [min(next_gw, last_gw)]

with st.spinner("Fikstürler alınıyor..."):
    fixtures, fixture_source = load_fixtures(last_gw)
names = club_names(bootstrap)
strength = club_strength(fixtures, sorted(names))
entries, done, todo = league_frames(details)
if not entries:
    st.error("Lig takımları alınamadı.")
    st.stop()
entry_api = {le: int(row.get("entry_id") or le) for le, row in entries.items()}
my_le = next((le for le, eid in entry_api.items() if eid == my_entry), next(iter(entries)))

with st.spinner("Kadrolar alınıyor..."):
    squads_by_entry = load_squads(tuple(entry_api.values()), current)
squads = {le: squads_by_entry.get(eid, []) for le, eid in entry_api.items()}

remaining_gws = sorted(set(todo["GW"].tolist())) if not todo.empty else []
proj_gws = sorted(set(gws) | set(remaining_gws))
proj = player_projections(bootstrap, fixtures, strength, proj_gws)
pos_by = dict(zip(proj["element"], proj["pos"])) if not proj.empty else {}
params = team_score_params(done, entries)
league_mean = params["_league"]["mean"]

squad_xp: dict[tuple[int, int], float] = {}
xi_by: dict[tuple[int, int], list[int]] = {}
for gw in proj_gws:
    col = f"GW{gw}"
    xp_map = dict(zip(proj["element"], proj[col])) if col in proj else {}
    for le, squad in squads.items():
        if squad:
            total, xi = best_xi(xp_map, pos_by, squad)
            squad_xp[(le, gw)] = total
            xi_by[(le, gw)] = xi
near = [v for (le, gw), v in squad_xp.items() if gw in gws]
xp_scale = (league_mean / (sum(near) / len(near))) if near and sum(near) > 0 else 1.0
mu = {(le, gw): blended_mu(squad_xp.get((le, gw)), params[le]["mean"], gw - next_gw, league_mean, xp_scale)
      for le in entries for gw in proj_gws}

if not strength.attrs.get("has_scores"):
    st.warning("Biten maç skorları bulunamadı; kulüp gücü lig ortalaması kabul edildi (fikstür etkisi nötr).")

tabs = st.tabs(["⚔️ GW tahminleri", "🏁 Sezon simülasyonu", "📅 Fikstür kolaylığı", "⭐ Oyuncu xP", "🧠 Model"])

with tabs[0]:
    gw_choice = st.select_slider("GW", options=gws, value=gws[0]) if len(gws) > 1 else gws[0]
    matches = todo[todo["GW"] == gw_choice]
    if matches.empty:
        st.info(f"GW{gw_choice} için H2H eşleşmesi bulunamadı.")
    else:
        rows = []
        for _, m in matches.iterrows():
            a, b = int(m["le1"]), int(m["le2"])
            ma, mb = mu[(a, gw_choice)], mu[(b, gw_choice)]
            pa, pd_, pb = win_probability(ma, params[a]["sd"], mb, params[b]["sd"])
            rows.append({"a": a, "b": b, "Ev": entry_label(entries[a]), "Deplasman": entry_label(entries[b]),
                         "Tahmini skor": f"{ma:.0f} – {mb:.0f}", "Ev %": round(100 * pa),
                         "Beraberlik %": round(100 * pd_, 1), "Dep %": round(100 * pb)})
        frame = pd.DataFrame(rows)
        mine = frame[(frame["a"] == my_le) | (frame["b"] == my_le)]
        if not mine.empty:
            r = mine.iloc[0]
            home = r["a"] == my_le
            c1, c2, c3 = st.columns(3)
            c1.metric("Senin maçın", f"vs {r['Deplasman'] if home else r['Ev']}")
            c2.metric("Kazanma olasılığın", f"%{r['Ev %'] if home else r['Dep %']}")
            c3.metric("Tahmini skor", r["Tahmini skor"] if home else " – ".join(reversed(r["Tahmini skor"].split(" – "))))
        long = frame.melt(id_vars=["Ev", "Deplasman"], value_vars=["Ev %", "Beraberlik %", "Dep %"],
                          var_name="Sonuç", value_name="%")
        long["Maç"] = long["Ev"] + " vs " + long["Deplasman"]
        fig = px.bar(long, x="%", y="Maç", color="Sonuç", orientation="h", barmode="stack", text="%",
                     color_discrete_map={"Ev %": "#00c77b", "Beraberlik %": "#9aa7b0", "Dep %": "#e05a5a"},
                     title=f"GW{gw_choice} kazanma olasılıkları")
        fig.update_layout(margin=dict(l=10, r=10, t=50, b=10), legend_title_text="", height=90 + 60 * len(frame),
                          xaxis_range=[0, 100])
        st.plotly_chart(fig, width="stretch")
        st.dataframe(frame.drop(columns=["a", "b"]), hide_index=True, width="stretch")
        with st.expander("Maç detayı: önerilen ilk 11'ler ve kilit oyuncular"):
            labels = {f"{r['Ev']} vs {r['Deplasman']}": (r["a"], r["b"]) for r in rows}
            pick = st.selectbox("Maç", list(labels))
            cols = st.columns(2)
            col = f"GW{gw_choice}"
            for side, le in zip(cols, labels[pick]):
                with side:
                    st.markdown(f"**{entry_label(entries[le])}**")
                    xi = xi_by.get((le, gw_choice), [])
                    if not xi:
                        st.caption("Kadro alınamadı.")
                        continue
                    view = proj[proj["element"].isin(xi)][["Oyuncu", "Mevki", "Kulüp", col, "Oynama %"]]
                    st.dataframe(view.rename(columns={col: "xP"}).sort_values("xP", ascending=False),
                                 hide_index=True, width="stretch")
                    bench = [e for e in squads.get(le, []) if e not in xi]
                    if bench:
                        bview = proj[proj["element"].isin(bench)][["Oyuncu", col]].rename(columns={col: "xP"})
                        st.caption("Yedekte önerilen: " + ", ".join(f"{r.Oyuncu} ({r.xP:.1f})" for r in bview.itertuples()))
            st.caption("İlk 11, Draft diziliş kurallarına (1 GK, 3-5 DEF, 2-5 MID, 1-3 FWD) uygun en yüksek xP'li dizilimdir.")

with tabs[1]:
    if todo.empty:
        st.info("Kalan H2H maçı yok; sezon tamamlanmış görünüyor.")
    else:
        with st.spinner(f"{n_sims:,} sezon simüle ediliyor..."):
            summary, dist = simulate_season(entries, done, todo, mu, params, n_sims=n_sims)
        me = summary[summary["le"] == my_le]
        if not me.empty:
            r = me.iloc[0]
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Beklenen sıran", f"{r['Beklenen sıra']:.1f}")
            c2.metric("Şampiyonluk", f"%{r['Şampiyonluk %']}")
            c3.metric("İlk 3", f"%{r['İlk 3 %']}")
            c4.metric("Sonuncu", f"%{r['Sonuncu %']}")
        st.dataframe(summary.drop(columns=["le"]), hide_index=True, width="stretch")
        heat = dist.set_index("Takım")
        fig = px.imshow(heat, text_auto=".0f", aspect="auto", color_continuous_scale="Greens",
                        labels=dict(x="Final sırası", y="", color="%"), title="Final sırası olasılık dağılımı (%)")
        fig.update_layout(margin=dict(l=10, r=10, t=50, b=10), height=120 + 32 * len(heat))
        st.plotly_chart(fig, width="stretch")
        st.caption(f"Kalan {len(todo)} H2H maçı {n_sims:,} kez simüle edildi. Eşitlikte atılan toplam puan kullanıldı.")

with tabs[2]:
    text, ease = club_fixture_table(fixtures, strength, names, gws)
    if ease.empty:
        st.info("Fikstür verisi bulunamadı.")
    else:
        gw_cols = [f"GW{g}" for g in gws]
        z = ease.set_index("Kulüp")[gw_cols].replace(0.0, None)
        fig = px.imshow(z, aspect="auto", color_continuous_scale="RdYlGn", zmin=1, zmax=5,
                        labels=dict(x="", y="", color="Kolaylık"), title="Kulüp fikstür kolaylığı (5 = en kolay)")
        fig.update_traces(text=text.set_index("Kulüp")[gw_cols].values, texttemplate="%{text}", textfont_size=10)
        fig.update_layout(margin=dict(l=10, r=10, t=50, b=10), height=140 + 26 * len(z))
        st.plotly_chart(fig, width="stretch")
        st.markdown("**Lig takımlarının fikstür kolaylığı** (kadrodaki oyuncuların kulüplerine göre)")
        ease_by_club = ease.set_index("Kulüp")["Ortalama"].to_dict()
        rows = []
        for le, squad in squads.items():
            sub = proj[proj["element"].isin(squad)]
            if sub.empty:
                continue
            rows.append({"Takım": entry_label(entries[le]),
                         "Ort. kolaylık": round(sum(ease_by_club.get(k, 3) for k in sub["Kulüp"]) / len(sub), 2),
                         f"{len(gws)} GW kadro xP": round(sum(squad_xp.get((le, g), 0) for g in gws), 1)})
        if rows:
            st.dataframe(pd.DataFrame(rows).sort_values(f"{len(gws)} GW kadro xP", ascending=False),
                         hide_index=True, width="stretch")
        st.caption("E = ev, D = deplasman. Kolaylık; kulübün beklenen attığı ve yediği golden hesaplanır.")

with tabs[3]:
    try:
        status = load_element_status(league_id)
    except DraftAPIError:
        status = None
    srows = status.get("element_status", []) if isinstance(status, dict) else (status or [])
    owners = {int(r["element"]): r.get("owner") for r in srows if isinstance(r, dict) and r.get("element") is not None}
    owner_name = {int(row.get("entry_id") or le): entry_label(row) for le, row in entries.items()}
    owner_name.update({le: entry_label(row) for le, row in entries.items()})
    if not any(owners.values()):
        owners = {e: entry_api[le] for le, sq in squads.items() for e in sq}
    gw_cols = [f"GW{g}" for g in gws]
    view = proj[["element", "Oyuncu", "Mevki", "Kulüp", "Oynama %", *gw_cols]].copy()
    view[f"{len(gws)} GW xP"] = view[gw_cols].sum(axis=1).round(1)
    view["Sahibi"] = view["element"].map(lambda e: owner_name.get(owners.get(e), "🟢 Boşta") if owners.get(e) else "🟢 Boşta")
    c1, c2, c3 = st.columns(3)
    who = c1.selectbox("Göster", ["Boştaki oyuncular", "Benim kadrom", "Herkes"])
    posf = c2.multiselect("Mevki", ["GK", "DEF", "MID", "FWD"], default=["GK", "DEF", "MID", "FWD"])
    top_n = c3.slider("Kaç oyuncu", 10, 60, 25)
    if who == "Boştaki oyuncular":
        view = view[view["Sahibi"] == "🟢 Boşta"]
    elif who == "Benim kadrom":
        view = view[view["element"].isin(squads.get(my_le, []))]
    view = view[view["Mevki"].isin(posf)].sort_values(f"{len(gws)} GW xP", ascending=False).head(top_n)
    st.dataframe(view.drop(columns=["element"]), hide_index=True, width="stretch")
    if who != "Benim kadrom" and squads.get(my_le):
        st.markdown("**💡 Waiver önerisi** — kadrondaki en zayıf oyuncunun yerine aynı mevkide boştaki en iyi seçenek")
        mine = proj[proj["element"].isin(squads[my_le])].copy()
        mine["xp"] = mine[gw_cols].sum(axis=1)
        free = proj[proj["element"].map(lambda e: not owners.get(e))].copy()
        free["xp"] = free[gw_cols].sum(axis=1)
        ideas = []
        for pos in ["GK", "DEF", "MID", "FWD"]:
            m = mine[mine["Mevki"] == pos].sort_values("xp")
            f = free[free["Mevki"] == pos].sort_values("xp", ascending=False)
            if m.empty or f.empty:
                continue
            out_p, in_p = m.iloc[0], f.iloc[0]
            gain = in_p["xp"] - out_p["xp"]
            if gain > 0.5:
                ideas.append({"Mevki": pos, "Çıkar": f"{out_p['Oyuncu']} ({out_p['Kulüp']})",
                              "Al": f"{in_p['Oyuncu']} ({in_p['Kulüp']})", f"+xP ({len(gws)} GW)": round(gain, 1)})
        if ideas:
            st.dataframe(pd.DataFrame(ideas).sort_values(f"+xP ({len(gws)} GW)", ascending=False),
                         hide_index=True, width="stretch")
        else:
            st.caption("Şu an belirgin bir waiver kazancı görünmüyor.")

with tabs[4]:
    st.markdown(
        """
**Model üç katmandan oluşur:**

1. **Kulüp gücü:** Biten maç skorlarından her kulübün hücum ve savunma endeksi (1.0 = lig ortalaması). Az maç oynamış
   kulüpler 5 maçlık lig ortalamasıyla dengelenir; ev sahibine ~%10 avantaj verilir.
2. **Oyuncu xP:** Taban = %60 sezon maç başı puanı + %40 form; oynama olasılığı ve fikstür çarpanıyla ölçeklenir.
   GK/DEF için gol yememe olasılığı, MID/FWD için kulübün beklenen golü ağır basar. Çift maç haftasında iki maç toplanır.
3. **Takım ve lig:** Her kadrodan kurallara uygun en iyi ilk 11 seçilir. Yakın haftalarda kadro xP'si, uzak haftalarda
   takımın sezon ortalaması ağır basar. H2H olasılığı skor dağılımlarının normal yaklaşımıyla, sezon sonu Monte Carlo
   simülasyonuyla bulunur.
        """
    )
    bt = backtest(done, entries)
    if bt:
        c1, c2, c3 = st.columns(3)
        c1.metric("Geçmiş H2H isabeti", f"%{bt['isabet']:.0f}")
        c2.metric("Test edilen maç", bt["maç"])
        c3.metric("Brier skoru", f"{bt['brier']:.3f}", help="0 mükemmel, 0.25 yazı-tura. Düşük daha iyi.")
        st.caption("Geri test: her GW yalnızca o haftadan önceki sonuçlarla tahmin edildi; yazı-tura %50 isabet verir.")
    st.caption(f"Fikstür kaynağı: {fixture_source}. Kadrolar GW{current} seçimlerinden alınır.")
    sv = strength.reset_index().rename(columns={"club": "id"})
    if not sv.empty:
        sv.insert(0, "Kulüp", sv["id"].map(names))
        st.dataframe(sv.drop(columns=["id"]).rename(columns={"games": "Maç", "att": "Hücum", "def": "Savunma zaafı",
                                                             "gf": "Attığı", "ga": "Yediği"})
                     .round(2).sort_values("Hücum", ascending=False), hide_index=True, width="stretch")
