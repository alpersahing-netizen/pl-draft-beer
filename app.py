"""PL Draft Beer • giriş noktası: ortak ayarlar (yan menü) + sayfanın üstünde sabit menü."""
from __future__ import annotations

import streamlit as st

from fpldraft.analytics import entry_api_id, league_entries
from fpldraft.api import DraftAPIError
from fpldraft.scoring import current_event_id
from fpldraft.ui import UI_CSS, esc, load_bootstrap, load_details, load_game, resolve_league

st.set_page_config(page_title="PL Draft Beer", page_icon="⚽", layout="wide", initial_sidebar_state="collapsed")
st.markdown(
    """
<style>
:root { --accent: #00c77b; }
.block-container { padding-top: 3.2rem; padding-bottom: 3rem; max-width: 1100px; }
[data-testid="stMetric"] { background: rgba(0, 168, 107, .06); border: 1px solid rgba(0, 168, 107, .22); padding: .75rem; border-radius: .8rem; }
.small-note { opacity: .72; font-size: .82rem; }
.live-dot { display:inline-block; width:.55rem; height:.55rem; border-radius:50%; background:#00a86b; box-shadow:0 0 0 .22rem rgba(0,168,107,.15); margin-right:.4rem; }
@media (max-width: 700px) {
  .block-container { padding-left: .75rem; padding-right: .75rem; }
  h1 { font-size: 1.65rem !important; }
  [data-testid="stMetricValue"] { font-size: 1.35rem; }
}
.app-head { display:flex; align-items:center; gap:.6rem; flex-wrap:wrap; margin:.1rem 0 .3rem; }
.app-head .ttl { font-size:1.35rem; font-weight:800; line-height:1.2; }
.app-head .meta { opacity:.7; font-size:.82rem; }
/* üst menü: telefonda da tek satır, gerekirse yana kayar */
.st-key-topnav { flex-wrap: nowrap !important; overflow-x: auto; gap: .3rem !important; padding: .1rem 0 .35rem;
  border-bottom: 1px solid rgba(127,127,127,.22); margin-bottom: .5rem; scrollbar-width: none; }
.st-key-topnav::-webkit-scrollbar { display: none; }
.st-key-topnav [data-testid="stPageLink"] a { padding: .3rem .65rem; border-radius: 999px; white-space: nowrap; }
.st-key-topnav [data-testid="stPageLink"] a p { font-weight: 700; font-size: .92rem; }
@media (max-width: 640px) {
  .st-key-topnav [data-testid="stPageLink"] a { padding: .28rem .45rem; }
  .st-key-topnav [data-testid="stPageLink"] a p { font-size: .82rem; }
}
</style>
""",
    unsafe_allow_html=True,
)
st.markdown(UI_CSS, unsafe_allow_html=True)
from fpldraft.tema import theme_toggle
theme_toggle()

DEFAULT_TEAM_ID = 21111
DEFAULT_LEAGUE_ID = 1945
EXPECTED_LEAGUE = "PL Draft Beer"

# Linkle açılış: ...streamlit.app/?team=12345  (isteğe bağlı &league=1945)
_qp_team = str(st.query_params.get("team", "")).strip()
_qp_league = str(st.query_params.get("league", "")).strip()
link_team = int(_qp_team) if _qp_team.isdigit() and 0 < len(_qp_team) <= 9 and int(_qp_team) > 0 else None
link_league = _qp_league if _qp_league.isdigit() and 0 < len(_qp_league) <= 9 else ""

# Yan menüde yalnızca lig/takım ayarları (sayfa menüsü üstte).
with st.sidebar:
    st.header("Lig ayarları")
    team_id = int(st.number_input("Draft takım ID", min_value=1, value=link_team or DEFAULT_TEAM_ID, step=1))
    expected_name = st.text_input("Beklenen lig adı", value="" if link_team else EXPECTED_LEAGUE)
    manual_league = st.text_input("Manuel lig ID (yalnızca gerekirse)", value=link_league, help="Normalde boş bırakın; lig takım ID üzerinden çözülür.")
    if st.button("Veriyi şimdi yenile", width="stretch"):
        st.cache_data.clear()
        st.rerun()
    st.caption("Puan durumu 60 saniyede bir yenilenir. Ayarlar tüm sayfalarda geçerlidir.")
    st.caption(f"Paylaşılabilir link: sitenin adresinin sonuna **?team={team_id}** ekle.")
    st.caption("Koyu/açık tema: sağ üstteki ⋮ → Settings → Theme.")

try:
    bootstrap = load_bootstrap()
    game = load_game()
    event = current_event_id(game, bootstrap)
    if manual_league.strip():
        league_id = int(manual_league.strip())
        details = load_details(league_id)
        league = details.get("league") if isinstance(details.get("league"), dict) else {}
        league_name = str(league.get("name") or f"Lig {league_id}")
    else:
        try:
            league_id, league_name, details = resolve_league(team_id, expected_name)
        except DraftAPIError:
            if link_team:
                raise
            league_id = DEFAULT_LEAGUE_ID
            details = load_details(league_id)
            league = details.get("league") if isinstance(details.get("league"), dict) else {}
            league_name = str(league.get("name") or EXPECTED_LEAGUE)
except (DraftAPIError, ValueError) as exc:
    st.error(str(exc))
    st.info(
        "Takım ID sezonluk olduğu için eski bir ID yeni sezonda 404 döndürebilir. "
        "Güncel Draft takım ID'nizi girin veya resmi Draft lig URL'sindeki sayıyı manuel lig ID alanına yazın."
    )
    st.stop()

entries = league_entries(details)
entry_ids = tuple(sorted(entries))
entry_pairs = tuple((league_entry_id, entry_api_id(entries[league_entry_id])) for league_entry_id in entry_ids)
if not entry_pairs:
    st.error("Lig bulundu ancak league_entries listesi boş döndü.")
    st.stop()
my_league_entry_id = next(
    (league_entry_id for league_entry_id, row in entries.items() if entry_api_id(row) == team_id),
    entry_ids[0],
)
st.session_state["ctx"] = {
    "team_id": team_id,
    "league_id": league_id,
    "league_name": league_name,
    "details": details,
    "bootstrap": bootstrap,
    "game": game,
    "event": event,
    "entries": entries,
    "entry_ids": entry_ids,
    "entry_pairs": entry_pairs,
    "my_league_entry_id": my_league_entry_id,
}

PAGES = [
    st.Page("views/puan_durumu.py", title="Puan", icon="🏆", default=True),
    st.Page("views/fikstur.py", title="Fikstür", icon="📅"),
    st.Page("views/takim.py", title="Takım", icon="👥"),
    st.Page("views/oyuncu.py", title="Oyuncu", icon="⭐"),
    st.Page("views/tahmin.py", title="Tahmin", icon="🔮"),
]
# Streamlit'in kendi menüsü gizli: dar ekranda yan menüye kaçmasın diye kendi üst menümüzü çiziyoruz.
nav = st.navigation(PAGES, position="hidden")
bar = st.container(horizontal=True, key="topnav", gap="small", vertical_alignment="center")
for page in PAGES:
    bar.page_link(page, label=page.title, icon=page.icon)

st.markdown(
    f'<div class="app-head"><span class="ttl">⚽ {esc(league_name)}</span><span class="meta"><span class="live-dot"></span>'
    f"GW {int(event)} · takım {int(team_id)} · lig/takım değiştir: sol üstteki »</span></div>",
    unsafe_allow_html=True,
)
nav.run()
st.divider()
st.caption("Bu proje Premier League ile bağlantılı değildir. Herkese açık, belgelenmemiş FPL Draft API'sini salt okunur kullanır; API yapısı sezonlar arasında değişebilir.")
