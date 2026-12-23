"""GameRecorder: saves a frame per move from both sides, and writes game.json, game.pgn and the
click-through viewer (index.html) after every move so a game can be watched while it runs.
finish() adds the GIF and MP4 replays."""
import base64
import datetime
import html
import json
from pathlib import Path

import chess
import chess.pgn
import imageio.v2 as iio2
import imageio.v3 as iio
import numpy as np
from PIL import Image

from .render import king_svg, render_frame

PERSPECTIVES = ("white", "black")
VIEWER_TEMPLATE = Path(__file__).resolve().parent.parent / "viewer_template.html"


def _now():
    return datetime.datetime.now().isoformat(timespec="seconds")


def build_viewer_html(game_dir, manifest, inline=False):
    m = json.loads(json.dumps(manifest))          # copy
    m["links"] = not inline                       # download links only make sense next to the files
    if inline:                                    # embed frames as data URIs (for notebook preview)
        uri = lambda rel: "data:image/png;base64," + base64.b64encode((Path(game_dir) / rel).read_bytes()).decode()
        m["start_frames"] = {k: uri(v) for k, v in m["start_frames"].items()}
        for mv in m["moves"]:
            mv["frames"] = {k: uri(v) for k, v in mv["frames"].items()}
    payload = json.dumps(m).replace("</", "<\\/")  # can't break out of the <script> tag
    page = VIEWER_TEMPLATE.read_text().replace("__TITLE__", html.escape(f"{m['white']} vs {m['black']}"))
    page = page.replace("__KING_WHITE__", king_svg("white", 28)).replace("__KING_BLACK__", king_svg("black", 28))
    return page.replace("__GAME_JSON__", payload)


def winner_text(result, white, black):
    """Names the winner, so the result never depends on which side is listed first."""
    return {"1-0": f"{white} wins", "0-1": f"{black} wins", "1/2-1/2": "Draw"}.get(result, "Unfinished")


def _write_mp4(path, frames, fps):
    with iio2.get_writer(path, fps=fps, codec="libx264", quality=8, pixelformat="yuv420p", macro_block_size=8) as w:
        for f in frames:
            w.append_data(f)


class GameRecorder:
    def __init__(self, white, black, game_id, out_root="games", event="LLM chess", players=None):
        self.white, self.black, self.event = white, black, event
        self.players = players or {}
        self.game_id = game_id
        self.dir = Path(out_root) / game_id
        for side in PERSPECTIVES:
            (self.dir / "frames" / side).mkdir(parents=True, exist_ok=True)
        self.board = chess.Board()
        self.moves = []
        self.status, self.result, self.termination = "in_progress", "*", "In progress"
        self.started, self.ended = _now(), None
        self.resumes = []
        self._save_frame("Start", "", None)
        self.save()

    # ---- frames -------------------------------------------------------------------------
    def _save_frame(self, label, comment, lastmove, result=None):
        idx = len(self.moves)
        for side in PERSPECTIVES:
            render_frame(self.board, self.white, self.black, label, comment, lastmove,
                         flipped=(side == "black"), result=result).save(self.dir / "frames" / side / f"{idx:03d}.png")

    def push(self, move, comment="", meta=None):
        if isinstance(move, str):
            move = self.board.parse_san(move)
        if move not in self.board.legal_moves:
            raise ValueError(f"Illegal move {move} in {self.board.fen()}")
        ply = len(self.moves) + 1
        num = self.board.fullmove_number
        mover = "white" if self.board.turn == chess.WHITE else "black"
        san = self.board.san(move)
        self.board.push(move)
        label = f"{num}. {san}" if mover == "white" else f"{num}... {san}"
        self.moves.append(dict(ply=ply, move_number=num, color=mover, san=san, uci=move.uci(),
                               fen=self.board.fen(), comment=comment, meta=meta or {},
                               frames={s: f"frames/{s}/{ply:03d}.png" for s in PERSPECTIVES}))
        self._save_frame(label, comment, move)
        self.save()
        return san

    # ---- outputs ------------------------------------------------------------------------
    def cost_by_side(self):
        out = {"white": 0.0, "black": 0.0}
        for m in self.moves:
            out[m["color"]] += m["meta"].get("cost_usd", 0.0)
        return {k: round(v, 4) for k, v in out.items()}

    def manifest(self):
        finished = self.status == "finished"
        return dict(
            game_id=self.game_id, event=self.event, white=self.white, black=self.black,
            players=self.players, status=self.status, result=self.result, termination=self.termination,
            started=self.started, ended=self.ended, cost_usd=self.cost_by_side(), resumes=self.resumes,
            perspectives=list(PERSPECTIVES),
            start_frames={s: f"frames/{s}/000.png" for s in PERSPECTIVES},
            moves=self.moves, pgn="game.pgn", viewer="index.html",
            gif={s: f"game_{s}.gif" for s in PERSPECTIVES} if finished else None,
            mp4={s: f"game_{s}.mp4" for s in PERSPECTIVES} if finished else None,
        )

    def _write_pgn(self):
        game = chess.pgn.Game.from_board(self.board)
        game.headers.update(Event=self.event, White=self.white, Black=self.black, Result=self.result,
                            Date=f"{datetime.date.today():%Y.%m.%d}", Termination=self.termination)
        node = game
        for m in self.moves:
            node = node.next()
            if m["comment"]:
                node.comments = [m["comment"]]
        (self.dir / "game.pgn").write_text(str(game) + "\n")

    def save(self):
        m = self.manifest()
        (self.dir / "game.json").write_text(json.dumps(m, indent=2))
        (self.dir / "index.html").write_text(build_viewer_html(self.dir, m))
        self._write_pgn()
        return m

    @classmethod
    def load(cls, game_dir):
        """Rebuild a recorder from a saved game.json (e.g. to re-render a finished game's outputs)."""
        game_dir = Path(game_dir)
        m = json.loads((game_dir / "game.json").read_text())
        rec = cls.__new__(cls)
        rec.white, rec.black, rec.event = m["white"], m["black"], m.get("event", "LLM chess")
        rec.players, rec.game_id, rec.dir = m.get("players") or {}, m["game_id"], game_dir
        rec.board = chess.Board()
        for mv in m["moves"]:
            rec.board.push_uci(mv["uci"])
        rec.moves = m["moves"]
        rec.status, rec.result, rec.termination = m["status"], m["result"], m["termination"]
        rec.started, rec.ended = m["started"], m["ended"]
        rec.resumes = m.get("resumes", [])
        return rec

    def resume(self):
        """Continue an aborted game from its last recorded move."""
        if self.status != "aborted":
            raise ValueError(f"{self.dir} is {self.status}, not aborted")
        self.resumes.append(dict(at=_now(), ply=len(self.moves), after=self.termination))
        self.status, self.result, self.termination, self.ended = "in_progress", "*", "In progress", None
        return self.save()

    def refresh(self):
        """Re-render every frame (e.g. after a layout change), then the GIF/MP4 and pages."""
        moves, self.moves, self.board = self.moves, [], chess.Board()
        self._save_frame("Start", "", None)
        for m in moves:
            move = chess.Move.from_uci(m["uci"])
            self.board.push(move)
            self.moves.append(m)                                # frame index = ply
            label = f"{m['move_number']}{'.' if m['color'] == 'white' else '...'} {m['san']}"
            self._save_frame(label, m["comment"], move)
        if self.status == "finished":
            ended = self.ended
            self.finish(self.result, self.termination)
            self.ended = ended
        return self.save()

    def abort(self, reason):
        self.status, self.termination, self.ended = "aborted", f"Aborted: {reason}", _now()
        return self.save()

    def finish(self, result=None, termination=None, hold_last=3.0, sec_per_move=1.0):
        outcome = self.board.outcome(claim_draw=True)
        self.result = result or self.board.result(claim_draw=True)
        self.termination = termination or (outcome.termination.name.replace("_", " ").title() if outcome else "Unfinished")
        self.status, self.ended = "finished", _now()

        # redraw the final frame with the result
        last = self.moves[-1] if self.moves else None
        verdict = winner_text(self.result, self.white, self.black)
        label = (f"{last['move_number']}{'.' if last['color'] == 'white' else '...'} {last['san']}  \u00B7  {verdict}"
                 if last else verdict)
        self._save_frame(label, self.termination, chess.Move.from_uci(last["uci"]) if last else None, self.result)

        # GIF + MP4, one per perspective
        n = len(self.moves) + 1
        durations = [sec_per_move * 1000] * n
        durations[-1] = hold_last * 1000
        fps = 4
        for side in PERSPECTIVES:
            frames = [np.asarray(Image.open(self.dir / "frames" / side / f"{i:03d}.png")) for i in range(n)]
            iio.imwrite(self.dir / f"game_{side}.gif", frames, duration=durations, loop=0)
            video = [f for f, dur in zip(frames, durations) for _ in range(round(dur / 1000 * fps))]
            _write_mp4(self.dir / f"game_{side}.mp4", video, fps)
        return self.save()
