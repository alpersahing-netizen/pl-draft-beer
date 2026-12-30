"""Ortak veri yükleyiciler, kadro/saha çizimi ve sade arayüz yardımcıları (tüm sekmeler kullanır)."""
from __future__ import annotations

import html as _html
import itertools
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from typing import Any

import pandas as pd
import streamlit as st

from fpldraft.analytics import squad_view
from fpldraft.api import DraftAPI, DraftAPIError
from fpldraft.insights import players_left
from fpldraft.pitch import PITCH_CSS, build_pitch_html, point_breakdown
from fpldraft.scoring import calculate_team_live_score, effective_live_stats, player_indexes, player_statuses


def ctx() -> dict[str, Any]:
    """app.py'nin her çalıştırmada hazırladığı lig bağlamı."""
    return st.session_state["ctx"]


@st.cache_data(ttl=1800, show_spinner=False)
def load_bootstrap() -> dict[str, Any]:
    return DraftAPI().bootstrap()


@st.cache_data(ttl=300, show_spinner=False)
def load_game() -> dict[str, Any]:
    return DraftAPI().game()


@st.cache_data(ttl=900, show_spinner=False)
def resolve_league(entry_id: int, expected_name: str) -> tuple[int, str, dict[str, Any]]:
    resolved = DraftAPI().resolve_league_from_entry(entry_id, expected_name)
    return resolved.id, resolved.name, resolved.details


@st.cache_data(ttl=90, show_spinner=False)
def load_details(league_id: int) -> dict[str, Any]:
    return DraftAPI().league_details(league_id)


@st.cache_data(ttl=45, show_spinner=False)
def load_live_bundle(league_id: int, event: int, entry_pairs: tuple[tuple[int, int], ...]) -> dict[str, Any]:
    api = DraftAPI()
    bootstrap = api.bootstrap()
    live = api.live_event(event)
    fixtures = api.live_fixtures(live)
    picks_by_entry: dict[int, dict[str, Any]] = {}
    errors: dict[int, str] = {}
    with ThreadPoolExecutor(max_workers=min(6, max(1, len(entry_pairs)))) as pool:
        futures = {
            pool.submit(api.entry_picks, api_entry_id, event): league_entry_id
            for league_entry_id, api_entry_id in entry_pairs
        }
        for future in as_completed(futures):
            entry_id = futures[future]
            try:
                picks_by_entry[entry_id] = future.result()
            except Exception as exc:  # Keep the rest of the league visible.
                errors[entry_id] = str(exc)

    scores: dict[int, int] = {}
    bench: dict[int, int] = {}
    substitutions: dict[int, list[str]] = {}
    provisional: dict[int, int] = {}
    left: dict[int, dict[str, int]] = {}
    counts: dict[int, dict[str, int]] = {}
    for entry_id, picks in picks_by_entry.items():
        score = calculate_team_live_score(picks, bootstrap, live, fixtures)
        left[entry_id] = players_left(picks, bootstrap, fixtures, score.auto_subbed_in, score.auto_subbed_out)
        scores[entry_id] = score.points
        bench[entry_id] = score.bench_points
        substitutions[entry_id] = list(score.substitutions)
        provisional[entry_id] = score.provisional_bonus_players
        counts[entry_id] = status_counts(score)
    return {
        "counts": counts,
        "scores": scores,
        "bench": bench,
        "substitutions": substitutions,
        "provisional": provisional,
        "left": left,
        "owned": sorted({int(p["element"]) for picks in picks_by_entry.values() for p in picks.get("picks", []) if isinstance(p, dict) and p.get("element") is not None}),
        "errors": errors,
        "live": live,
        "fixtures": fixtures,
        "bootstrap": bootstrap,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }


@st.cache_data(ttl=600, show_spinner=False)
def load_comparison_data(entry_pairs: tuple[tuple[int, int], ...], gameweeks: tuple[int, ...]) -> dict[str, Any]:
    api = DraftAPI()
    bootstrap = api.bootstrap()
    event_points: dict[int, dict[int, int]] = {}
    picks: dict[tuple[int, int], dict[str, Any]] = {}

    def event_job(gw: int) -> tuple[int, dict[int, int]]:
        live = api.live_event(gw)
        fixtures = api.live_fixtures(live)
        stats = effective_live_stats(bootstrap, live, fixtures)
        return gw, {element_id: values["points"] for element_id, values in stats.items()}

    with ThreadPoolExecutor(max_workers=6) as pool:
        event_futures = {pool.submit(event_job, gw): gw for gw in gameweeks}
        pick_futures = {
            pool.submit(api.entry_picks, api_entry_id, gw): (league_entry_id, gw)
            for league_entry_id, api_entry_id in entry_pairs
            for gw in gameweeks
        }
        for future in as_completed(event_futures):
            gw, points = future.result()
            event_points[gw] = points
        for future in as_completed(pick_futures):
            key = pick_futures[future]
            try:
                picks[key] = future.result()
            except DraftAPIError:
                continue
    return {"event_points": event_points, "picks": picks}


@st.cache_data(ttl=300, show_spinner=False)
def load_element_status(league_id: int) -> dict[str, Any] | list[Any]:
    return DraftAPI().element_status(league_id)


def status_counts(score: Any) -> dict[str, int]:
    """İlk 11 (auto-sub sonrası) için bitti/oynuyor/oynayacak/oynamayacak sayıları."""
    return {key: int(getattr(score, key, 0) or 0) for key in ("played", "playing", "to_play", "not_playing")}


def counts_text(counts: dict[str, int] | None) -> str:
    """Sade metin: '6 oynadı · 1 oynuyor · 4 oynayacak'."""
    if not counts:
        return ""
    parts = [f'{counts.get("played", 0)} oynadı', f'{counts.get("playing", 0)} oynuyor', f'{counts.get("to_play", 0)} oynayacak']
    if counts.get("not_playing"):
        parts.append(f'{counts["not_playing"]} oynamayacak')
    return " · ".join(parts)


def counts_html(counts: dict[str, int] | None, align: str = "left") -> str:
    text = counts_text(counts)
    if not text:
        return ""
    return f'<div class="pdb-cnt{" r" if align == "right" else ""}">{esc(text)}</div>'


def left_text(counts: dict[str, int] | None) -> str:
    if not counts:
        return "—"
    remaining = counts.get("playing", 0) + counts.get("to_play", 0)
    if remaining == 0:
        return "✅ bitti"
    return f"{remaining} kaldı" + (f" ({counts['playing']} sahada)" if counts.get("playing") else "")


@st.cache_data(ttl=300, show_spinner=False)
def load_transactions(league_id: int) -> dict[str, Any] | list[Any]:
    return DraftAPI().transactions(league_id)


@st.cache_data(ttl=60, show_spinner=False)
def load_squad_bundle(entry_pairs: tuple[tuple[int, int], ...], event: int) -> dict[str, Any]:
    api = DraftAPI()
    bootstrap = api.bootstrap()
    live = api.live_event(event)
    fixtures = api.live_fixtures(live)
    picks: dict[int, dict[str, Any]] = {}
    errors: dict[int, str] = {}
    with ThreadPoolExecutor(max_workers=min(6, max(1, len(entry_pairs)))) as pool:
        futures = {
            pool.submit(api.entry_picks, api_entry_id, event): league_entry_id
            for league_entry_id, api_entry_id in entry_pairs
        }
        for future in as_completed(futures):
            entry_id = futures[future]
            try:
                picks[entry_id] = future.result()
            except DraftAPIError as exc:
                errors[entry_id] = str(exc)
    return {"bootstrap": bootstrap, "live": live, "fixtures": fixtures, "picks": picks, "errors": errors}


# ---------------------------------------------------------------- kaydırmasız tablo
_ROW_PX = 35


def table(data: Any, *, max_rows: int | None = None, key: str | None = None, **kwargs: Any) -> None:
    """st.dataframe ama içinde dikey kaydırma olmadan: yükseklik satır sayısına göre ayarlanır.

    Uzun listelerde ilk `max_rows` satır gösterilir; altında 'Tümünü göster' düğmesi çıkar.
    """
    kwargs.pop("height", None)
    frame = data if isinstance(data, pd.DataFrame) else getattr(data, "data", None)
    n = len(frame) if frame is not None else 0
    if max_rows and isinstance(data, pd.DataFrame) and n > max_rows:
        show_all = st.toggle(f"Tümünü göster ({n})", value=False, key=key or f"tbl_{id(data)}")
        if not show_all:
            data = data.head(max_rows)
            n = max_rows
    kwargs.setdefault("width", "stretch")
    st.dataframe(data, height=_ROW_PX * (max(n, 1) + 1) + 3, **kwargs)


_DETAIL_KEYS = itertools.count()


def render_squad(
    entry_id: int,
    team_name: str,
    bundle: dict[str, Any],
    official_points: int | None = None,
    show_title: bool = True,
) -> None:
    if show_title:
        st.subheader(team_name)
    picks = bundle["picks"].get(entry_id)
    if picks is None:
        st.warning("Bu takımın seçilen GW kadrosu alınamadı.")
        return
    view = squad_view(picks, bundle["bootstrap"], bundle["live"], bundle["fixtures"])
    score = view["score"]
    history = picks.get("entry_history") if isinstance(picks.get("entry_history"), dict) else {}
    recorded_pick_points = next(
        (int(history[key]) for key in ("event_points", "points", "total_points") if history.get(key) is not None),
        None,
    )
    if official_points is not None:
        total_label, total_value = "GW puanı", official_points
    elif view["points_available"]:
        total_label, total_value = "Canlı GW puanı", score.points
    elif recorded_pick_points is not None:
        total_label, total_value = "GW puanı", recorded_pick_points
    else:
        total_label, total_value = None, None
    if total_label:
        extra, line = "", ""
        if total_label == "Canlı GW puanı":
            confirmed = getattr(score, "confirmed_points", None)
            if confirmed is not None and int(confirmed) != int(total_value):
                extra = f" (kesin: {int(confirmed)})"
            line = counts_text(status_counts(score))
        st.markdown(
            f'<div class="pdb-sq"><b>{esc(team_name)}</b> · {total_label}: <b>{int(total_value)}</b>{esc(extra)}'
            + (f'<div class="pdb-cnt">{esc(line)}</div>' if line else "") + "</div>",
            unsafe_allow_html=True,
        )
    else:
        st.info("Bu GW için oyuncu puanları henüz API'de mevcut değil.")

    pitch_stats: dict = {}
    try:
        pitch_stats = effective_live_stats(bundle["bootstrap"], bundle["live"], bundle["fixtures"])
        statuses = player_statuses(bundle["bootstrap"], bundle["live"], bundle["fixtures"]) if official_points is None else {}
        st.markdown(
            PITCH_CSS
            + build_pitch_html(
                picks,
                bundle["bootstrap"],
                pitch_stats,
                score.auto_subbed_in,
                score.auto_subbed_out,
                view["points_available"],
                bundle["live"],
                bundle["fixtures"],
                statuses,
                getattr(score, "projected_subs", ()),
            ),
            unsafe_allow_html=True,
        )
    except Exception as exc:  # Saha çizilemezse tablolar yine görünsün.
        st.caption(f"Saha görünümü oluşturulamadı: {exc}")
    if score.substitutions:
        st.caption("Auto-sub: " + "; ".join(score.substitutions))

    with st.expander("Tablo görünümü ve oyuncu puan detayı"):
        if view["points_available"] and pitch_stats:
            _, player_names = player_indexes(bundle["bootstrap"])
            ordered = [
                int(p["element"])
                for p in sorted(picks.get("picks", []), key=lambda p: int(p.get("position") or 99))
                if isinstance(p, dict) and p.get("element") is not None
            ]
            chosen = st.selectbox(
                "Oyuncu puan detayı",
                ordered,
                format_func=lambda e: f"{player_names.get(e, e)} · {int((pitch_stats.get(e) or {}).get('points') or 0)} puan",
                key=f"detail_{entry_id}_{next(_DETAIL_KEYS)}",
            )
            detail = point_breakdown(chosen, bundle["bootstrap"], bundle["live"], bundle["fixtures"], pitch_stats)
            if detail:
                table(pd.DataFrame(detail), hide_index=True)
            else:
                st.caption("Bu oyuncu için bu GW'de puan kalemi yok.")
        st.markdown("**İlk 11 · GK / DEF / MID / FWD**")
        table(pd.DataFrame(view["starters"]), hide_index=True)
        st.markdown("**Yedekler · GK / DEF / MID / FWD**")
        table(pd.DataFrame(view["bench"]), hide_index=True)


# ---------------------------------------------------------------- sade arayüz yardımcıları
def esc(value: Any) -> str:
    """Takım/lig adlarını HTML'e güvenli basmak için."""
    return _html.escape(str(value if value is not None else ""), quote=True)


# Renkler sabit değil: metin 'inherit', çizgi/zeminler yarı saydam gri → açık ve koyu temada aynı düzgün durur.
UI_CSS = """<style>
.pdb-hero{border:1px solid rgba(0,168,107,.35);background:rgba(0,168,107,.07);border-radius:16px;padding:14px 16px;margin:.2rem 0 .8rem}
.pdb-k{font-size:.72rem;text-transform:uppercase;letter-spacing:.06em;opacity:.7;font-weight:700}
.pdb-score{display:grid;grid-template-columns:minmax(0,1fr) auto minmax(0,1fr);align-items:center;gap:10px;margin:6px 0}
.pdb-score .t{font-weight:700;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.pdb-score .t.r{text-align:right}
.pdb-score .t.me{color:#00a86b}
.pdb-score .s{font-size:2rem;font-weight:900;font-variant-numeric:tabular-nums;white-space:nowrap}
.pdb-bar{height:8px;border-radius:99px;background:rgba(127,127,127,.25);overflow:hidden}
.pdb-bar i{display:block;height:100%;background:#00a86b}
.pdb-row2{display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;font-size:.82rem;opacity:.75;margin-top:6px}
.pdb-mc{border:1px solid rgba(127,127,127,.28);border-radius:14px;padding:10px 12px;margin:.15rem 0 .1rem}
.pdb-mc.mine{border-color:#00a86b;box-shadow:0 0 0 1px #00a86b inset}
.pdb-mc .st{display:flex;justify-content:space-between;font-size:.75rem;opacity:.7}
.pdb-mc .pdb-score .s{font-size:1.45rem}
.pdb-ic{border:1px solid rgba(127,127,127,.28);border-radius:14px;padding:10px 12px;min-height:104px}
.pdb-ic .e{font-size:1.2rem}
.pdb-ic .h{font-size:.68rem;text-transform:uppercase;letter-spacing:.05em;opacity:.7;font-weight:700;margin-top:2px}
.pdb-ic .b{font-weight:800;font-size:1rem;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.pdb-ic .d{font-size:.8rem;opacity:.75}
.pdb-cnt{flex:1 1 0;min-width:0;font-size:.72rem;font-weight:400;opacity:.65;line-height:1.3;margin:.1rem 0 0}
.pdb-cnt.r{text-align:right}
.pdb-sq{font-size:.85rem;line-height:1.35;margin:.5rem 0 .1rem}
.pdb-gw{text-align:center;font-weight:800;font-size:1.05rem;white-space:nowrap;padding:0 .4rem}
.pdb-mst{display:flex;justify-content:space-between;font-size:.72rem;opacity:.65;margin:0}
.pdb-msc{font-size:1.35rem;font-weight:900;font-variant-numeric:tabular-nums;white-space:nowrap;text-align:center;padding:0 .2rem}
/* maç kartı (Fikstür): sade, iki takım eşit genişlikte, adlar düz yazı */
[class*="st-key-mc_"]{box-sizing:border-box !important;border:1px solid rgba(127,127,127,.25);border-radius:12px;
padding:8px 12px 10px !important;gap:.2rem !important;margin-bottom:.25rem}
[class*="st-key-mc_mine_"]{border-color:#00a86b}
[class*="st-key-mc_"] [data-testid="stMarkdownContainer"] p{margin:0}
[class*="st-key-mcr_"]{display:grid !important;grid-template-columns:minmax(0,1fr) 4.2rem minmax(0,1fr) !important;align-items:center;gap:.4rem !important}
[class*="st-key-mcr_"] > div{width:auto !important;min-width:0 !important;max-width:none !important}
[class*="st-key-mcr_"] button{width:100% !important;min-height:2rem;padding:.15rem .2rem !important;border:none !important;background:transparent !important}
[class*="st-key-mcr_"] button p{font-weight:700;font-size:.95rem;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
[class*="st-key-mcr_"] button > div,[class*="st-key-mcr_"] button span{width:100%;min-width:0}
[class*="st-key-mcr_"] > div:nth-child(1) button > div{justify-content:flex-start !important}
[class*="st-key-mcr_"] > div:nth-child(3) button > div{justify-content:flex-end !important}
[class*="st-key-mcr_"] > div:nth-child(1) button p{text-align:left}
[class*="st-key-mcr_"] > div:nth-child(3) button p{text-align:right}
[class*="st-key-mc_"] [data-testid="stMarkdown"],[class*="st-key-mc_"] [data-testid="stMarkdown"] > div{margin:0 !important}
[class*="st-key-mc_"] [data-testid="stMarkdownContainer"]{margin:0 !important}
[class*="st-key-fx_"][class*="_on"] button p{color:#00a86b !important;text-decoration:underline;text-underline-offset:3px}
.pdb-msc{text-align:center}
.pdb-cntrow{padding-bottom:.15rem;display:grid;grid-template-columns:minmax(0,1fr) 4.2rem minmax(0,1fr);gap:.4rem}
.pdb-cntrow .pdb-cnt:last-child{text-align:right}
.pdb-cntrow .pdb-cnt{margin:0}
@media (max-width:640px){.pdb-score .s{font-size:1.6rem}.pdb-mc .pdb-score .s{font-size:1.25rem}
[class*="st-key-mc_"]{padding:6px 8px 8px !important}
[class*="st-key-mcr_"],.pdb-cntrow{grid-template-columns:minmax(0,1fr) 3.4rem minmax(0,1fr) !important}
[class*="st-key-mcr_"] button p{font-size:.82rem}.pdb-msc{font-size:1.05rem}.pdb-cnt{font-size:.62rem}}
</style>"""


def score_html(home: str, away: str, score: str, me_side: int | None = None) -> str:
    h_cls = "t me" if me_side == 1 else "t"
    a_cls = "t r me" if me_side == 2 else "t r"
    return (f'<div class="pdb-score"><span class="{h_cls}">{esc(home)}</span>'
            f'<span class="s">{esc(score)}</span><span class="{a_cls}">{esc(away)}</span></div>')


def insight_card(icon: str, head: str, big: Any, detail: Any) -> str:
    return (f'<div class="pdb-ic"><div class="e">{esc(icon)}</div><div class="h">{esc(head)}</div>'
            f'<div class="b">{esc(big)}</div><div class="d">{esc(detail)}</div></div>')


# ---------------------------------------------------------------- açık / koyu tema
_DARK_CSS = """<style>
[data-testid="stApp"],[data-testid="stHeader"],[data-testid="stBottomBlockContainer"]{background:#0e1117 !important;color:#e8eaed !important}
[data-testid="stSidebar"]{background:#1a1c24 !important}
[data-testid="stApp"] h1,[data-testid="stApp"] h2,[data-testid="stApp"] h3,[data-testid="stApp"] h4,
[data-testid="stApp"] p,[data-testid="stApp"] li,[data-testid="stApp"] label,[data-testid="stApp"] summary,
[data-testid="stCaptionContainer"],[data-testid="stMarkdownContainer"],[data-testid="stWidgetLabel"]{color:#e8eaed !important}
[data-testid="stApp"] button[kind="secondary"],[data-testid="stBaseButton-secondary"]{background:#1a1c24 !important;color:#e8eaed !important;border-color:rgba(232,234,237,.22) !important}
[data-testid="stApp"] button[kind="secondary"]:hover{border-color:#00a86b !important;color:#00c77b !important}
[data-testid="stApp"] [data-baseweb="input"],[data-testid="stApp"] [data-baseweb="select"]>div,
[data-testid="stApp"] [data-baseweb="input"] input,[data-testid="stApp"] textarea{background:#1a1c24 !important;color:#e8eaed !important;border-color:rgba(232,234,237,.22) !important}
[data-baseweb="popover"] ul,[data-baseweb="popover"] li{background:#1a1c24 !important;color:#e8eaed !important}
[data-testid="stExpander"] details{background:#12151c !important;border-color:rgba(232,234,237,.15) !important}
[data-testid="stPageLink"] a p{color:#e8eaed !important}
[data-testid="stDataFrame"]{filter:invert(.92) hue-rotate(180deg)}
[data-testid="stApp"] hr{border-color:rgba(232,234,237,.15) !important}
</style>"""


def theme_toggle() -> None:
    """Yan menüde 'Koyu tema' anahtarı. Seçim adres çubuğunda (?tema=koyu) saklanır, yenilemede korunur."""
    dark_default = st.query_params.get("tema") == "koyu"
    dark = st.sidebar.toggle("🌙 Koyu tema", value=dark_default, key="theme_dark")
    if dark != dark_default:
        if dark:
            st.query_params["tema"] = "koyu"
        else:
            st.query_params.pop("tema", None)
    if dark:
        st.markdown(_DARK_CSS, unsafe_allow_html=True)
