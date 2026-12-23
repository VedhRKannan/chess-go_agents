"""Game loop: alternate agents, record every move, end on mate/draw/forfeit or the move limit."""
import time

import chess
import chess.engine

from .agents import AgentAPIError, Forfeit
from .recorder import GameRecorder
from .site import build_index

MAX_FULL_MOVES = 80
ADJUDICATE_CP = 300          # at the move limit: |Stockfish eval| >= 3 pawns wins, otherwise a draw
ADJUDICATE_TIME = 3.0


def adjudicate(board, max_full_moves=MAX_FULL_MOVES, stockfish_path="stockfish"):
    with chess.engine.SimpleEngine.popen_uci(stockfish_path) as eng:
        info = eng.analyse(board, chess.engine.Limit(time=ADJUDICATE_TIME))
    cp = info["score"].white().score(mate_score=100000)
    shown = f"{cp / 100:+.2f}" if abs(cp) < 100000 else ("mate" if cp > 0 else "-mate")
    if cp >= ADJUDICATE_CP:
        return "1-0", f"Move limit ({max_full_moves}), Stockfish eval {shown}"
    if cp <= -ADJUDICATE_CP:
        return "0-1", f"Move limit ({max_full_moves}), Stockfish eval {shown}"
    return "1/2-1/2", f"Move limit ({max_full_moves}), Stockfish eval {shown}"


def play_game(white, black, game_id, out_root="games", event="LLM chess", max_full_moves=MAX_FULL_MOVES,
              resume=False):
    if resume:                                   # continue an aborted game from its last move
        rec = GameRecorder.load(f"{out_root}/{game_id}")
        if (rec.white, rec.black) != (white.name, black.name):
            raise ValueError(f"{game_id} was {rec.white} vs {rec.black}, not {white.name} vs {black.name}")
        rec.resume()
    else:
        rec = GameRecorder(white.name, black.name, game_id, out_root=out_root, event=event,
                           players={"white": white.info(), "black": black.info()})
    build_index(out_root)
    note = f" (resumed after {len(rec.moves)} half-moves)" if resume else ""
    print(f"{white.name} (White) vs {black.name} (Black) -> {rec.dir}{note}")
    try:
        while True:
            if rec.board.is_game_over(claim_draw=True):
                rec.finish()
                break
            if rec.board.fullmove_number > max_full_moves:
                rec.finish(*adjudicate(rec.board, max_full_moves))
                break
            agent = white if rec.board.turn == chess.WHITE else black
            t0 = time.time()
            try:
                d = agent.choose_move(rec.board.copy())
            except Forfeit as e:
                rec.finish("0-1" if agent is white else "1-0", f"Forfeit: {e}")
                break
            san = rec.push(d.move, d.comment, d.meta)
            num = rec.moves[-1]["move_number"]
            dots = "." if rec.moves[-1]["color"] == "white" else "..."
            cost = d.meta.get("cost_usd", 0)
            print(f"{num}{dots} {san:<7} {agent.name:<16} {time.time() - t0:6.1f}s  ${cost:.3f}  {d.comment}", flush=True)
            build_index(out_root)
    except (Exception, KeyboardInterrupt) as e:      # includes AgentAPIError: abort, don't score
        rec.abort(f"{type(e).__name__}: {e}")
        build_index(out_root)
        raise
    build_index(out_root)
    m = rec.manifest()
    print(f"Result: {m['result']} ({m['termination']}); cost {m['cost_usd']}")
    return rec
