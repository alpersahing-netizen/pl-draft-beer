"""Saha (pitch) görünümü ve oyuncu puan detayı."""
from __future__ import annotations

import html
from collections import defaultdict
from typing import Any, Iterable

from fpldraft.scoring import LIVE, NO_FIXTURE, NO_SHOW, NOT_IN_XI, live_index, player_indexes

POS_ORDER = (1, 2, 3, 4)  # GK, DEF, MID, FWD

STAT_LABELS = {
    "minutes": "Süre",
    "goals_scored": "Gol",
    "assists": "Asist",
    "clean_sheets": "Gol yememe",
    "goals_conceded": "Yenen gol",
    "own_goals": "Kendi kalesine gol",
    "penalties_saved": "Kurtarılan penaltı",
    "penalties_missed": "Kaçırılan penaltı",
    "yellow_cards": "Sarı kart",
    "red_cards": "Kırmızı kart",
    "saves": "Kurtarış",
    "bonus": "Bonus",
    "bps": "BPS",
    "defensive_contribution": "Savunma katkısı",
    "clearances_blocks_interceptions": "Uzaklaştırma/blok/top kesme",
    "recoveries": "Top kazanma",
    "tackles": "Müdahale",
}

# Kulüp formaları: (gövde, kol, şerit rengi veya None, yaka)
# Kısa adlar FPL bootstrap "short_name" alanıyla eşleşir.
CLUB_KITS: dict[str, tuple[str, str, str | None, str]] = {
    "ARS": ("#EF0107", "#FFFFFF", None, "#FFFFFF"),
    "AVL": ("#670E36", "#95BFE5", None, "#95BFE5"),
    "BOU": ("#DA291C", "#000000", "#000000", "#000000"),
    "BRE": ("#E30613", "#E30613", "#FFFFFF", "#000000"),
    "BHA": ("#0057B8", "#0057B8", "#FFFFFF", "#FFFFFF"),
    "BUR": ("#6C1D45", "#99D6EA", None, "#99D6EA"),
    "CHE": ("#034694", "#034694", None, "#FFFFFF"),
    "CRY": ("#1B458F", "#1B458F", "#C4122E", "#C4122E"),
    "EVE": ("#003399", "#003399", None, "#FFFFFF"),
    "FUL": ("#FFFFFF", "#000000", None, "#000000"),
    "IPS": ("#0044A9", "#FFFFFF", None, "#FFFFFF"),
    "LEE": ("#FFFFFF", "#FFFFFF", None, "#1D428A"),
    "LEI": ("#003090", "#003090", None, "#FDBE11"),
    "LIV": ("#C8102E", "#C8102E", None, "#F6EB61"),
    "MCI": ("#6CABDD", "#6CABDD", None, "#FFFFFF"),
    "MUN": ("#DA291C", "#DA291C", None, "#000000"),
    "NEW": ("#FFFFFF", "#000000", "#000000", "#000000"),
    "NFO": ("#DD0000", "#DD0000", None, "#FFFFFF"),
    "SOU": ("#FFFFFF", "#D71920", "#D71920", "#000000"),
    "SUN": ("#FFFFFF", "#EB172B", "#EB172B", "#000000"),
    "TOT": ("#FFFFFF", "#FFFFFF", None, "#132257"),
    "WHU": ("#7A263A", "#1BB1E7", None, "#1BB1E7"),
    "WOL": ("#FDB913", "#FDB913", None, "#231F20"),
    "COV": ("#59CBE8", "#59CBE8", None, "#FFFFFF"),
    "MID": ("#E21A23", "#E21A23", None, "#FFFFFF"),
    "HUL": ("#F18A01", "#000000", "#000000", "#000000"),
    "SHU": ("#FFFFFF", "#EE2737", "#EE2737", "#000000"),
    "WAT": ("#FBEE23", "#ED2127", None, "#000000"),
    "NOR": ("#FFF200", "#00A650", None, "#00A650"),
    "LUT": ("#F78F1E", "#002D62", None, "#002D62"),
    "WBA": ("#FFFFFF", "#122F67", "#122F67", "#122F67"),
    "STK": ("#FFFFFF", "#E03A3E", "#E03A3E", "#E03A3E"),
}
GK_KIT = ("#1f2937", "#1f2937", None, "#facc15")


def _fallback_kit(club: str) -> tuple[str, str, str | None, str]:
    palette = ["#2563eb", "#dc2626", "#16a34a", "#9333ea", "#ea580c", "#0891b2", "#be123c", "#4d7c0f"]
    color = palette[sum(map(ord, club or "?")) % len(palette)]
    return (color, color, None, "#FFFFFF")


def _text_on(hex_color: str) -> str:
    h = hex_color.lstrip("#")
    try:
        r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return "#ffffff"
    return "#0b1220" if (0.299 * r + 0.587 * g + 0.114 * b) > 160 else "#ffffff"


def club_kit(club: str) -> tuple[str, str, str | None, str]:
    return CLUB_KITS.get((club or "").upper(), _fallback_kit(club))


def jersey_svg(club: str, goalkeeper: bool = False) -> str:
    """Kulüp renklerinde küçük forma. Kaleciler: kulüp renginde kol + koyu gövde."""
    body, sleeve, stripe, collar = club_kit(club)
    if goalkeeper:
        body, stripe, collar = GK_KIT[0], None, body
    stripes = ""
    if stripe:
        stripes = "".join(f'<rect x="{x}" y="7" width="3" height="29" fill="{stripe}"/>' for x in (12.5, 18.5, 24.5))
    edge = "rgba(0,0,0,.45)" if _text_on(body) == "#0b1220" else "rgba(255,255,255,.35)"
    return (
        '<svg viewBox="0 0 40 40" aria-hidden="true">'
        f'<path d="M13 4 L8 6 L2 12 L7 18 L10 16 L10 7 Z" fill="{sleeve}" stroke="{edge}" stroke-width=".8"/>'
        f'<path d="M27 4 L32 6 L38 12 L33 18 L30 16 L30 7 Z" fill="{sleeve}" stroke="{edge}" stroke-width=".8"/>'
        f'<path d="M10 7 L13 4 Q20 9 27 4 L30 7 L30 36 L10 36 Z" fill="{body}" stroke="{edge}" stroke-width=".8"/>'
        f"{stripes}"
        f'<path d="M13 4 Q20 9 27 4" fill="none" stroke="{collar}" stroke-width="2"/>'
        "</svg>"
    )


def _club_color(club: str) -> str:
    body, sleeve, stripe, collar = club_kit(club)
    return next((c for c in (body, stripe, sleeve, collar) if c and c.upper() != "#FFFFFF"), "#e5e7eb")


def club_badge(club: str, text: str | None = None) -> str:
    """Kulüp renginde küçük etiket. text verilirse etikette o yazılır (örn. 'LIV (D)')."""
    bg = _club_color(club)
    return f'<span class="fpl-clubtag" style="background:{bg};color:{_text_on(bg)}">{html.escape(text or club)}</span>'


PITCH_CSS = """<style>
.fpl-pitch{position:relative;border-radius:14px;padding:10px 4px 4px;margin:.4rem 0 .3rem;
border:2px solid rgba(255,255,255,.55);
background:
 radial-gradient(circle at 50% 50%,transparent 35px,rgba(255,255,255,.35) 36px,rgba(255,255,255,.35) 38px,transparent 39px),
 linear-gradient(180deg,transparent calc(50% - 1px),rgba(255,255,255,.35) calc(50% - 1px),rgba(255,255,255,.35) calc(50% + 1px),transparent calc(50% + 1px)),
 repeating-linear-gradient(180deg,#1f8a4c 0 34px,#1b7d44 34px 68px)}
.fpl-row{display:flex;justify-content:space-evenly;align-items:flex-start;margin:4px 0 12px}
.fpl-p{position:relative;width:19%;max-width:92px;text-align:center}
.fpl-p summary{list-style:none;cursor:pointer;outline:none}
.fpl-p summary::-webkit-details-marker{display:none}
.fpl-p[open]{z-index:9999}
.fpl-p[open] .fpl-name{background:#00c77b;color:#062014}
.fpl-shirt{height:36px;display:flex;justify-content:center;align-items:flex-end}
.fpl-shirt svg{width:36px;height:36px;filter:drop-shadow(0 2px 2px rgba(0,0,0,.35))}
.fpl-clubtag{display:inline-block;margin-top:2px;padding:0 5px;border-radius:6px;font-size:.6rem;font-weight:800;letter-spacing:.03em;box-shadow:0 1px 2px rgba(0,0,0,.35);white-space:nowrap}
.fpl-fxnone{display:inline-block;margin-top:2px;padding:0 5px;border-radius:6px;font-size:.6rem;font-weight:700;background:#e5e7eb;color:#334155}
.fpl-name{background:#0f1b2d;color:#fff;font-size:.68rem;font-weight:600;padding:2px 3px;border-radius:4px 4px 0 0;
white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.fpl-pts{background:#00c77b;color:#062014;font-size:.74rem;font-weight:800;padding:1px 3px;border-radius:0 0 4px 4px}
.fpl-club{line-height:1;display:flex;flex-wrap:wrap;justify-content:center;gap:2px}
.fpl-p.subin .fpl-pts{background:#ffd54a}
.fpl-p.subout summary{opacity:.45}
.fpl-p.idle .fpl-pts{background:#9aa7b0}
.fpl-pop{position:absolute;z-index:9999;left:50%;transform:translateX(-50%);top:100%;margin-top:4px;width:200px;max-width:80vw;
background:#0f1b2d;color:#f5f7fa;border:1px solid #00c77b;border-radius:8px;padding:6px 8px;text-align:left;
font-size:.72rem;box-shadow:0 8px 24px rgba(0,0,0,.6)}
.fpl-p:first-child .fpl-pop{left:0;transform:none}
.fpl-p:last-child .fpl-pop{left:auto;right:0;transform:none}
.fpl-p:only-child .fpl-pop{left:50%;right:auto;transform:translateX(-50%)}
.fpl-pop table{width:100%;border-collapse:collapse;margin:0}
.fpl-pop td{padding:1px 2px;border:none;background:transparent;color:#f5f7fa}
.fpl-pop td:last-child{text-align:right;font-weight:700}
.fpl-pop .fx{color:#00c77b;font-weight:700;padding-top:3px}
.fpl-pop .tot td{border-top:1px solid rgba(255,255,255,.3);padding-top:3px}
.fpl-pop .hint{opacity:.6;font-size:.62rem;margin-top:3px}
.fpl-bench{display:flex;justify-content:space-evenly;gap:4px;margin:.1rem 0 .3rem;padding:6px 4px;border-radius:10px;
background:rgba(127,127,127,.16)}
.fpl-legend{font-size:.68rem;opacity:.75;margin-bottom:.6rem}
.fpl-live{position:absolute;top:-4px;left:0;z-index:2;background:#e11d48;color:#fff;font-size:.55rem;font-weight:800;
padding:0 4px;border-radius:4px;letter-spacing:.03em;box-shadow:0 1px 2px rgba(0,0,0,.4)}
.fpl-arrow{position:absolute;top:-6px;right:2px;z-index:2;font-size:1.05rem;font-weight:900;line-height:1;
text-shadow:0 1px 2px rgba(0,0,0,.6)}
.fpl-arrow.dn{color:#ff6b6b}.fpl-arrow.up{color:#4ade80}
.fpl-note{display:inline-block;margin-top:2px;padding:0 4px;border-radius:5px;font-size:.55rem;font-weight:700;
background:rgba(15,27,45,.85);color:#fff;white-space:nowrap}
.fpl-p.notxi .fpl-pts{background:#9aa7b0}
@media (max-width:700px){.fpl-name{font-size:.6rem}.fpl-pts{font-size:.66rem}.fpl-shirt svg{width:30px;height:30px}.fpl-shirt{height:30px}
.fpl-clubtag,.fpl-fxnone{font-size:.55rem;padding:0 3px}}
</style>"""


def _club_names(bootstrap: dict[str, Any]) -> dict[int, str]:
    return {
        int(t["id"]): str(t.get("short_name") or t.get("name") or t["id"])
        for t in bootstrap.get("teams", [])
        if isinstance(t, dict) and t.get("id") is not None
    }


def point_breakdown(
    element_id: int,
    bootstrap: dict[str, Any],
    live_payload: dict[str, Any],
    fixtures: list[dict[str, Any]],
    stats: dict[int, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Oyuncunun puan kalemleri: [{'Maç', 'Kalem', 'Değer', 'Puan'}].

    Draft event/{gw}/live 'explain' listesindeki puan getiren kalemler kullanılır.
    Devam eden maçta resmî bonus yoksa geçici bonus ayrı satır olarak eklenir.
    """
    clubs = _club_names(bootstrap)
    fixture_names = {}
    for fx in fixtures or []:
        if isinstance(fx, dict) and fx.get("id") is not None:
            fixture_names[int(fx["id"])] = (
                f"{clubs.get(int(fx.get('team_h') or 0), '?')} - {clubs.get(int(fx.get('team_a') or 0), '?')}"
            )
    row = live_index(live_payload).get(int(element_id), {})
    lines: list[dict[str, Any]] = []
    for item in row.get("explain", []) or []:
        if isinstance(item, list) and len(item) == 2:  # eski [[stats], fixture] biçimi
            item = {"stats": item[0], "fixture": item[1]}
        if not isinstance(item, dict):
            continue
        match = fixture_names.get(int(item.get("fixture") or 0), "Maç")
        for stat in item.get("stats", []) or []:
            if not isinstance(stat, dict):
                continue
            ident = str(stat.get("identifier") or stat.get("stat") or "")
            pts = int(stat.get("points") or 0)
            if ident == "bps" or (pts == 0 and ident != "minutes"):
                continue
            lines.append({
                "Maç": match,
                "Kalem": STAT_LABELS.get(ident, ident.replace("_", " ").capitalize()),
                "Değer": int(stat.get("value") or 0),
                "Puan": pts,
            })
    values = stats.get(int(element_id)) or {}
    extra = int(values.get("points") or 0) - int(values.get("raw_points") or 0)
    if extra:
        lines.append({"Maç": "Canlı", "Kalem": "Geçici bonus (BPS sırası)", "Değer": int(values.get("bps") or 0), "Puan": extra})
    if not lines and values and int(values.get("points") or 0) != 0:
        lines.append({"Maç": "-", "Kalem": "Toplam (detay API'de yok)", "Değer": int(values.get("minutes") or 0), "Puan": int(values.get("points") or 0)})
    return lines


def _popup(name: str, lines: list[dict[str, Any]], total: str, bps: int, upcoming: str = "") -> str:
    body, last = [], None
    for line in lines:
        if line["Maç"] != last:
            body.append(f'<tr><td class="fx" colspan="2">{html.escape(str(line["Maç"]))}</td></tr>')
            last = line["Maç"]
        label = line["Kalem"] + (f' ({line["Değer"]})' if line["Kalem"] != "Bonus" else "")
        body.append(f"<tr><td>{html.escape(label)}</td><td>{line['Puan']:+d}</td></tr>")
    if not lines:
        msg = f"Maçı henüz başlamadı: {upcoming}" if upcoming else "Bu GW henüz/hiç oynamadı."
        body.append(f'<tr><td colspan="2">{html.escape(msg)}</td></tr>')
    body.append(f'<tr class="tot"><td>Toplam · BPS {bps}</td><td>{html.escape(total)}</td></tr>')
    return (f'<div class="fpl-pop"><b>{html.escape(name)}</b><table>{"".join(body)}</table>'
            '<div class="hint">Kapatmak için oyuncuya tekrar tıkla</div></div>')


def build_pitch_html(
    picks: dict[str, Any],
    bootstrap: dict[str, Any],
    stats: dict[int, dict[str, Any]],
    auto_subbed_in: Iterable[int] = (),
    auto_subbed_out: Iterable[int] = (),
    has_live_data: bool = True,
    live_payload: dict[str, Any] | None = None,
    fixtures: list[dict[str, Any]] | None = None,
    statuses: dict[int, str] | None = None,
    tentative: Iterable[int] = (),
) -> str:
    """picks: /entry/{id}/event/{gw}; stats: effective_live_stats çıktısı.

    Oyuncu kartının altında kulüp adı yazılmaz (forma zaten kulübü gösterir).
    Maçı henüz başlamamış oyuncunun altına rakip ve ev/deplasman yazılır: 'LIV (D)'.
    """
    players, names = player_indexes(bootstrap)
    clubs = _club_names(bootstrap)
    sub_in, sub_out = set(auto_subbed_in), set(auto_subbed_out)
    statuses = statuses or {}
    tentative = set(tentative)
    rows = sorted(
        (p for p in picks.get("picks", []) if isinstance(p, dict) and p.get("element") is not None),
        key=lambda p: int(p.get("position") or 99),
    )

    # kulüp → bu GW'deki maçları (maç, evde mi)
    team_fixtures: dict[int, list[tuple[dict[str, Any], bool]]] = defaultdict(list)
    for fx in fixtures or []:
        if not isinstance(fx, dict):
            continue
        if fx.get("team_h") is not None:
            team_fixtures[int(fx["team_h"])].append((fx, True))
        if fx.get("team_a") is not None:
            team_fixtures[int(fx["team_a"])].append((fx, False))

    def upcoming(team_id: int) -> tuple[str, str]:
        """(HTML etiket, düz metin) — sadece başlamamış maçlar için."""
        if not fixtures:
            return "", ""
        items = team_fixtures.get(team_id, [])
        if not items:
            return '<span class="fpl-fxnone">Maç yok</span>', "maç yok"
        pending = [(fx, home) for fx, home in items if not fx.get("started")]
        if not pending:
            return "", ""
        tags, texts = [], []
        for fx, home in pending:
            opp = clubs.get(int(fx["team_a"] if home else fx["team_h"]), "?")
            label = f"{opp} ({'E' if home else 'D'})"
            tags.append(club_badge(opp, label))
            texts.append(label)
        return "".join(tags), ", ".join(texts)

    def live_minute(team_id: int) -> int:
        return max(
            (int(fx.get("minutes") or 0) for fx, _ in team_fixtures.get(team_id, [])
             if fx.get("started") and not fx.get("finished")),
            default=0,
        )

    def etype(pick: dict[str, Any]) -> int:
        return int(players.get(int(pick["element"]), {}).get("element_type") or 0)

    def card(pick: dict[str, Any]) -> str:
        el_id = int(pick["element"])
        player = players.get(el_id, {})
        name = names.get(el_id, str(el_id))
        team_id = int(player.get("team") or 0)
        club = clubs.get(team_id, "")
        values = stats.get(el_id)
        mins = int((values or {}).get("minutes") or 0)
        pts = str(int(values.get("points") or 0)) if (values is not None and has_live_data) else "—"
        status = statuses.get(el_id)
        cls, mark, arrow, note = ["fpl-p"], "", "", ""
        if el_id in sub_out:
            cls.append("subout")
            arrow = '<span class="fpl-arrow dn">↓</span>'
        elif el_id in sub_in:
            cls.append("subin")
            arrow = '<span class="fpl-arrow up">↑</span>'
        elif mins == 0:
            cls.append("idle")
        if status == NOT_IN_XI:
            cls.append("notxi")
            note = "İlk 11'de yok"
        elif status == NO_SHOW:
            note = "Oynamadı"
        live_badge = ""
        if status == LIVE:
            minute = live_minute(team_id)
            live_badge = f'<span class="fpl-live">CANLI{f" {minute}" + chr(39) if minute else ""}</span>'
        if (el_id in sub_out or el_id in sub_in) and el_id in tentative:
            cls.append("tent")
        shirt = jersey_svg(club, goalkeeper=etype(pick) == 1)
        lines = point_breakdown(el_id, bootstrap, live_payload or {}, fixtures or [], stats) if has_live_data else []
        tag_html, tag_text = upcoming(team_id)
        if note and status != NO_FIXTURE:
            tag_html = f'<span class="fpl-note">{html.escape(note)}</span>' + tag_html
            tag_text = note + (f" · {tag_text}" if tag_text else "")
        under = f'<div class="fpl-club">{tag_html}</div>' if tag_html else ""
        return (
            f'<details name="fpl-detail" class="{" ".join(cls)}"><summary title="{html.escape(name)} ({html.escape(club)}) · {mins} dk · detay için tıkla">'
            f'{live_badge}{arrow}<div class="fpl-shirt">{shirt}</div>'
            f'<div class="fpl-name">{html.escape(name)}{mark}</div>'
            f'<div class="fpl-pts">{pts}</div>'
            f"{under}</summary>"
            f'{_popup(name, lines, pts, int((values or {}).get("bps") or 0), tag_text)}</details>'
        )

    starters = [p for p in rows if int(p.get("position") or 99) <= 11]
    bench = [p for p in rows if int(p.get("position") or 99) > 11]
    lines_html = []
    for pos in POS_ORDER:
        group = [p for p in starters if etype(p) == pos]
        if group:
            lines_html.append('<div class="fpl-row">' + "".join(card(p) for p in group) + "</div>")
    other = [p for p in starters if etype(p) not in POS_ORDER]
    if other:
        lines_html.append('<div class="fpl-row">' + "".join(card(p) for p in other) + "</div>")
    out = '<div class="fpl-pitch">' + "".join(lines_html) + "</div>"
    if bench:
        out += '<div class="fpl-bench">' + "".join(card(p) for p in bench) + "</div>"
    out += ('<div class="fpl-legend">Oyuncuya tıkla: puan detayı · <b>↓</b> soluk: auto-sub ile çıktı · '
            "<b>↑</b> sarı: auto-sub ile girdi (maç sürerken tahmini) · <b>CANLI</b>: maçı sürüyor · "
            "<b>İlk 11'de yok</b>: maçı başladı, oynamıyor · <b>LIV (D)</b>: başlamamış maçı (E = ev, D = deplasman)</div>")
    return out