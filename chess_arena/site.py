"""games/index.html: a list of every game (finished, running or aborted) linking to its viewer."""
import html
import json
from pathlib import Path

from .render import king_svg

PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>LLM chess games</title>
<style>
  :root { --bg:#18181b; --panel:#232327; --line:#3a3a40; --fg:#f0f0f0; --muted:#a0a0aa; --accent:#baca2b; }
  body { margin:0; background:var(--bg); color:var(--fg); font:15px/1.4 -apple-system, BlinkMacSystemFont, "Segoe UI", Arial, sans-serif; }
  main { max-width:1100px; margin:0 auto; padding:24px; }
  h1 { font-size:22px; margin:0 0 4px; }
  .lead { color:var(--muted); margin:0 0 20px; }
  .grid { display:grid; grid-template-columns:repeat(auto-fill, minmax(260px, 1fr)); gap:16px; }
  a.card { display:block; background:var(--panel); border:1px solid var(--line); border-radius:8px; overflow:hidden; color:inherit; text-decoration:none; }
  a.card:hover { border-color:var(--muted); }
  a.card img { width:100%; display:block; aspect-ratio:640/824; object-fit:cover; }
  .body { padding:10px 12px 12px; }
  .row { display:grid; grid-template-columns:26px 1fr auto 1.4em; align-items:center; gap:6px; padding:5px 0; }
  .row + .row { border-top:1px solid var(--line); }
  .row .name { font-weight:600; min-width:0; }
  .chip { width:26px; height:26px; border-radius:5px; display:flex; align-items:center; justify-content:center; }
  .chip.white { background:#3a3a40; } .chip.black { background:#d4d4d8; }
  .chip svg { width:24px; height:24px; }
  .tag { font-size:11px; font-weight:700; letter-spacing:.04em; padding:2px 6px; border-radius:4px; }
  .tag.white { background:#f0f0f0; color:#18181b; } .tag.black { background:#0a0a0c; color:#f0f0f0; border:1px solid #5a5a62; }
  .row .model { display:block; color:var(--muted); font-size:12px; font-weight:400; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
  .row .cost { color:var(--muted); font-size:12px; }
  .row .pts { font-weight:700; font-size:17px; text-align:right; }
  .row.win .name, .row.win .pts { color:#f6d365; }
  .row.lose .name, .row.lose .pts { color:var(--muted); }
  .res { margin-top:8px; font-weight:600; }
  .res.win { color:#f6d365; }
  .small { color:var(--muted); font-size:13px; margin-top:2px; }
  .live { color:#f6f669; }
  .aborted { color:#f87171; }
  .empty { color:var(--muted); }
</style>
</head>
<body>
<main>
  <h1>LLM chess games</h1>
  <p class="lead">Click a game to step through it move by move. Games in progress update as they're played, so refresh to see new moves.</p>
  <div class="grid">
__CARDS__
  </div>
</main>
</body>
</html>
"""


PTS = {"1-0": ("1", "0"), "0-1": ("0", "1"), "1/2-1/2": ("\u00BD", "\u00BD")}


def _card(gdir, m):
    """White's row first, Black's second (the card image is from White's side), with each
    player's score on their own row and the winner named outright."""
    e = html.escape
    n = len(m["moves"])
    last = m["moves"][-1]["frames"]["white"] if n else m["start_frames"]["white"]
    cost = m.get("cost_usd") or {}
    players = m.get("players") or {}
    status = m.get("status", "finished")
    result = m.get("result") if status == "finished" else None
    pts = dict(zip(("white", "black"), PTS.get(result, ("", ""))))
    winner = {"1-0": "white", "0-1": "black"}.get(result)

    rows = []
    for col in ("white", "black"):
        cls = "row" + ((" win" if winner == col else " lose") if winner else "")
        trophy = "\U0001F3C6 " if winner == col else ""
        model = (players.get(col) or {}).get("model", "")
        sub = " \u00B7 ".join(x for x in (e(model), f"${cost[col]:.2f}" if cost.get(col) else "") if x)
        rows.append(f'<div class="{cls}"><span class="chip {col}">{king_svg(col, 24)}</span>'
                    f'<span class="name">{trophy}{e(m[col])}<span class="model">{sub}</span></span>'
                    f'<span class="tag {col}">{col.upper()}</span>'
                    f'<span class="pts">{pts[col]}</span></div>')

    if status == "in_progress":
        res = '<div class="res live">\u25CF In progress</div>'
    elif status == "aborted":
        res = '<div class="res aborted">Aborted</div>'
    elif winner:
        res = (f'<div class="res win">{pts["white"]}\u2013{pts["black"]} \u00B7 {e(m[winner])} wins</div>'
               f'<div class="small">{e(m["termination"])}</div>')
    else:
        res = (f'<div class="res">\u00BD\u2013\u00BD \u00B7 Draw</div>'
               f'<div class="small">{e(m["termination"])}</div>')
    full_moves = (n + 1) // 2
    return (f'    <a class="card" href="{e(gdir)}/index.html">'
            f'<img loading="lazy" src="{e(gdir)}/{e(last)}" alt="">'
            f'<div class="body">{"".join(rows)}{res}'
            f'<div class="small">{full_moves} moves · {e((m.get("started") or "")[:10])}</div>'
            f'</div></a>')


def build_index(out_root="games"):
    root = Path(out_root)
    games = []
    for f in root.glob("*/game.json"):
        if f.parent.name.startswith("test_"):      # pipeline test output from test.ipynb
            continue
        try:
            games.append((f.parent.name, json.loads(f.read_text())))
        except (json.JSONDecodeError, OSError):
            continue
    games.sort(key=lambda g: g[1].get("started") or "", reverse=True)
    cards = "\n".join(_card(d, m) for d, m in games) or '    <p class="empty">No games yet.</p>'
    (root / "index.html").write_text(PAGE.replace("__CARDS__", cards))
