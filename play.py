"""Play one game from the command line.

    .venv/bin/python play.py claude gemini            # Claude (White) vs Gemini (Black)
    .venv/bin/python play.py stockfish openai --id sf_vs_gpt

Players: claude, openai, gemini, stockfish. Output goes to games/<id>/; games/index.html lists every game.
"""
import argparse
import shutil
import sys
from pathlib import Path

from chess_arena import AGENTS, play_game
from chess_arena.match import MAX_FULL_MOVES


def make(kind, log_path):
    if kind == "stockfish":
        return AGENTS[kind]()
    return AGENTS[kind](log_path=log_path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("white", choices=AGENTS)
    ap.add_argument("black", choices=AGENTS)
    ap.add_argument("--id", help="game folder name (default: <white>_vs_<black>)")
    ap.add_argument("--out", default="games")
    ap.add_argument("--max-moves", type=int, default=MAX_FULL_MOVES)
    ap.add_argument("--overwrite", action="store_true", help="replace an existing game folder with the same id")
    ap.add_argument("--resume", action="store_true", help="continue an aborted game from its last move")
    a = ap.parse_args()

    game_id = a.id or f"{a.white}_vs_{a.black}"
    gdir = Path(a.out) / game_id
    if a.resume:
        if not (gdir / "game.json").exists():
            sys.exit(f"{gdir} has no game to resume")
    elif gdir.exists():
        if not a.overwrite:
            sys.exit(f"{gdir} already exists; pass --overwrite or choose another --id")
        shutil.rmtree(gdir)
    gdir.mkdir(parents=True, exist_ok=a.resume)
    log = gdir / "api_log.jsonl"
    white, black = make(a.white, log), make(a.black, log)
    try:
        play_game(white, black, game_id, out_root=a.out, max_full_moves=a.max_moves, resume=a.resume)
    finally:
        for p in (white, black):
            if hasattr(p, "close"):
                p.close()


if __name__ == "__main__":
    main()
