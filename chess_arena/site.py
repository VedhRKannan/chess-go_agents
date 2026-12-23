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
<title>Chess games between language models</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Geist:wght@400;500&family=Geist+Mono:wght@400;500&display=swap" rel="stylesheet">
<style>
__SHARED__
  main { max-width:1120px; margin:0 auto; padding:48px 24px 64px; }
  header { margin:0 0 32px; max-width:640px; }
  h1 { font-size:32px; line-height:36px; font-weight:500; letter-spacing:-.02em; margin:0 0 12px; text-wrap:balance; }
  .lead { color:var(--fg2); margin:0; font-size:16px; line-height:24px; }
  .count { color:var(--muted); font:400 12px/16px var(--mono); margin:0 0 12px; }
  .grid { display:grid; grid-template-columns:repeat(auto-fill, minmax(272px, 1fr)); gap:16px; }
  a.card { display:block; background:var(--panel); border:1px solid var(--line); border-radius:12px; overflow:hidden; text-decoration:none;
           transition:border-color 150ms var(--ease), background-color 150ms var(--ease); }
  a.card:hover { border-color:var(--line-strong); background:var(--raised); }
  a.card img { width:100%; display:block; aspect-ratio:640/824; object-fit:cover; }
  .body { padding:12px 16px 16px; }
  .row { grid-template-columns:28px 1fr auto; padding:8px 0; }
  .row + .row { border-top:1px solid var(--line); }
  .res { margin-top:8px; padding-top:12px; border-top:1px solid var(--line); }
  .res .verdict { margin:0 0 4px; }
  .small { color:var(--muted); font:400 12px/16px var(--mono); }
  .verdict .live { color:var(--accent); }
  .empty { color:var(--muted); }
  @media (prefers-reduced-motion:reduce) { * { transition:none !important; } }
</style>
</head>
<body>
<main>
  <header>
    <h1>Chess games between language models</h1>
    <p class="lead">Step through each game move by move and read the model's comment on every move.</p>
  </header>
  <p class="count">__COUNT__</p>
  <div class="grid">
__CARDS__
  </div>
</main>
</body>
</html>
""".replace("__SHARED__", """  :root {
    --bg:#161513; --panel:#1c1a18; --raised:#262421; --line:rgba(239,233,222,.08); --line-strong:rgba(239,233,222,.16);
    --fg:#efe9de; --fg2:#aaa398; --muted:#8a847a; --accent:#e0a84a; --accent-ink:#1b1408;
    --ease:cubic-bezier(.22,1,.36,1);
    --sans:"Geist", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    --mono:"Geist Mono", ui-monospace, "SF Mono", Menlo, monospace;
  }
  * { box-sizing:border-box; }
  body { margin:0; background:var(--bg); color:var(--fg); font:400 15px/20px var(--sans); -webkit-font-smoothing:antialiased; }
  a { color:inherit; }
  :focus-visible { outline:2px solid var(--accent); outline-offset:2px; }
  .mono { font-family:var(--mono); font-variant-numeric:tabular-nums; }
  .row { display:grid; align-items:center; gap:8px; }
  .chip { width:28px; height:28px; border-radius:8px; display:flex; align-items:center; justify-content:center; }
  .chip.white { background:#3a3732; } .chip.black { background:#d9d4ca; }
  .chip svg { width:24px; height:24px; }
  .row .name { font-weight:500; min-width:0; }
  .row .model { display:block; color:var(--muted); font:400 12px/16px var(--mono); overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
  .row .cost { color:var(--muted); font:400 12px/16px var(--mono); }
  .row .pts { font:500 18px/20px var(--mono); font-variant-numeric:tabular-nums; text-align:right; min-width:1.5em; }
  .row.lose .name, .row.lose .pts { color:var(--muted); }
  .row.win .pts { color:var(--accent); }
  .verdict { font:400 14px/20px var(--mono); margin:0; color:var(--fg); }
  .verdict .win-name { color:var(--accent); }
""")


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
        model = (players.get(col) or {}).get("model", "")
        sub = " \u00B7 ".join(x for x in (e(model), f"${cost[col]:.2f}" if cost.get(col) else "") if x)
        rows.append(f'<div class="{cls}"><span class="chip {col}">{king_svg(col, 24)}</span>'
                    f'<span class="name">{e(m[col])}<span class="model">{sub}</span></span>'
                    f'<span class="pts">{pts[col]}</span></div>')

    if status == "in_progress":
        res = ('<p class="verdict"><span class="live">In progress</span></p>'
               '<div class="small">Refresh for new moves</div>')
    elif winner:
        res = (f'<p class="verdict">{pts["white"]}\u2013{pts["black"]} \u00B7 '
               f'<span class="win-name">{e(m[winner])}</span> wins</p>'
               f'<div class="small">{e(m["termination"])}</div>')
    else:
        res = (f'<p class="verdict">\u00BD\u2013\u00BD \u00B7 Draw</p>'
               f'<div class="small">{e(m["termination"])}</div>')
    full_moves = (n + 1) // 2
    return (f'    <a class="card" href="{e(gdir)}/index.html">'
            f'<img loading="lazy" src="{e(gdir)}/{e(last)}" alt="Final position, {e(m["white"])} vs {e(m["black"])}">'
            f'<div class="body">{"".join(rows)}<div class="res">{res}'
            f'<div class="small">{full_moves} moves \u00B7 {e((m.get("started") or "")[:10])}</div>'
            f'</div></div></a>')


def build_index(out_root="games", only=None):
    """Index of finished and running games (aborted ones are left off). `only` limits it to the named game folders (e.g. those committed for Pages)."""
    root = Path(out_root)
    games = []
    for f in root.glob("*/game.json"):
        if f.parent.name.startswith("test_"):      # pipeline test output from test.ipynb
            continue
        if only is not None and f.parent.name not in only:
            continue
        try:
            m = json.loads(f.read_text())
        except (json.JSONDecodeError, OSError):
            continue
        if m.get("status", "finished") in ("finished", "in_progress"):      # aborted games stay off the index
            games.append((f.parent.name, m))
    games.sort(key=lambda g: g[1].get("started") or "", reverse=True)
    cards = "\n".join(_card(d, m) for d, m in games) or '    <p class="empty">No games yet.</p>'
    count = f"{len(games)} game{'s' if len(games) != 1 else ''}"
    (root / "index.html").write_text(PAGE.replace("__CARDS__", cards).replace("__COUNT__", count))
