"""Chess-playing agents.

Every LLM gets the same stateless prompt each turn: move history, FEN, an ASCII board and the full
list of legal moves. It answers with JSON {"move": <SAN>, "comment": <one sentence>}. An answer that
is not a legal move is sent back with an error, up to MAX_ATTEMPTS tries; after that the agent forfeits.
"""
import functools
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

import chess
import chess.engine
from dotenv import dotenv_values

MAX_ATTEMPTS = 3          # tries to produce a legal move before forfeiting
API_RETRIES = 3           # extra whole-call retries on API/network errors (on top of SDK retries)
API_RETRY_WAIT = 30       # seconds between those retries

KEYS_FILE = Path(__file__).resolve().parent.parent / "keys.env"

MOVE_SCHEMA = {
    "type": "object",
    "properties": {
        "move": {"type": "string", "description": "Your move, copied exactly from the legal move list (SAN)."},
        "comment": {"type": "string", "description": "One short sentence for spectators explaining the move."},
    },
    "required": ["move", "comment"],
    "additionalProperties": False,
}

SYSTEM_PROMPT = """You are playing a game of chess against another player. Play to win.

Each turn you receive the game so far, the current position, and the complete list of legal moves.
Choose the best move you can find.

Reply with JSON only, in this form:
{"move": "<one move copied exactly from the legal move list, in SAN>", "comment": "<one short sentence, at most 15 words, explaining the idea of your move for spectators>"}"""


OUT_OF_CREDIT = ("credit balance is too low", "credits are depleted", "insufficient_quota")


class Forfeit(Exception):
    """The agent could not produce a legal move."""


class AgentAPIError(Exception):
    """The provider kept failing; the game should be aborted, not scored."""


@dataclass
class Decision:
    move: chess.Move
    comment: str
    meta: dict = field(default_factory=dict)


def _keys():
    return dotenv_values(KEYS_FILE) if KEYS_FILE.exists() else {}


def describe_position(board: chess.Board) -> str:
    color = "White" if board.turn == chess.WHITE else "Black"
    history = chess.Board().variation_san(board.move_stack) if board.move_stack else "(no moves yet)"
    rows = []
    for rank in range(7, -1, -1):
        row = [str(board.piece_at(chess.square(f, rank)) or ".") for f in range(8)]
        rows.append(f"{rank + 1}  " + " ".join(row))
    ascii_board = "\n".join(rows) + "\n   a b c d e f g h"
    legal = ", ".join(sorted(board.san(m) for m in board.legal_moves))
    return (
        f"You are playing {color}.\n\n"
        f"Moves so far: {history}\n\n"
        f"Current position (FEN): {board.fen()}\n\n"
        f"Board (uppercase = White, lowercase = Black, White starts at the bottom):\n{ascii_board}\n\n"
        f"It is move {board.fullmove_number}, {color} to play.\n"
        f"Legal moves: {legal}"
    )


def _parse_move(board, text):
    """Return (move, comment) or raise ValueError with a message to show the model."""
    try:
        data = json.loads(text)
        raw, comment = str(data["move"]).strip(), str(data.get("comment", "")).strip()
    except Exception:
        raise ValueError(f"Your reply was not valid JSON of the form {{\"move\": ..., \"comment\": ...}}: {text[:200]!r}")
    for parse in (board.parse_san, board.parse_uci):
        try:
            return parse(raw), comment
        except ValueError:
            pass
    raise ValueError(f"'{raw}' is not a legal move in this position.")


class LLMAgent:
    provider = "?"

    def __init__(self, name, model, price_in, price_out, effort="high", log_path=None):
        self.name, self.model = name, model
        self.price_in, self.price_out = price_in, price_out   # USD per 1M tokens
        self.effort = effort
        self.log_path = log_path

    def info(self):
        return dict(name=self.name, provider=self.provider, model=self.model, effort=self.effort,
                    price_per_mtok=[self.price_in, self.price_out])

    # subclasses return (text, input_tokens, output_tokens, extra_meta)
    def _call(self, system, prompt):
        raise NotImplementedError

    def _call_with_retry(self, system, prompt):
        for i in range(API_RETRIES + 1):
            try:
                return self._call(system, prompt)
            except Exception as e:  # network/API failure after the SDK's own retries
                if i == API_RETRIES or any(x in str(e).lower() for x in OUT_OF_CREDIT):
                    raise AgentAPIError(f"{self.name}: {type(e).__name__}: {e}") from e
                print(f"  [{self.name}] API error ({type(e).__name__}: {str(e)[:150]}); retrying in {API_RETRY_WAIT}s")
                time.sleep(API_RETRY_WAIT)

    def _log(self, record):
        if self.log_path:
            with open(self.log_path, "a") as f:
                f.write(json.dumps(record) + "\n")

    def choose_move(self, board: chess.Board) -> Decision:
        prompt = describe_position(board)
        meta = dict(agent=self.name, model=self.model, input_tokens=0, output_tokens=0, seconds=0.0,
                    cost_usd=0.0, attempts=0, rejected=[])
        feedback = ""
        for attempt in range(1, MAX_ATTEMPTS + 1):
            t0 = time.time()
            text, tin, tout, extra = self._call_with_retry(SYSTEM_PROMPT, prompt + feedback)
            dt = time.time() - t0
            meta["attempts"] = attempt
            meta["input_tokens"] += tin
            meta["output_tokens"] += tout
            meta["seconds"] = round(meta["seconds"] + dt, 1)
            meta["cost_usd"] = round(meta["cost_usd"] + (tin * self.price_in + tout * self.price_out) / 1e6, 5)
            meta.update(extra)
            self._log(dict(agent=self.name, ply=len(board.move_stack) + 1, attempt=attempt, seconds=round(dt, 1),
                           input_tokens=tin, output_tokens=tout, reply=text, **extra))
            try:
                move, comment = _parse_move(board, text or "")
                return Decision(move, comment, meta)
            except ValueError as e:
                meta["rejected"].append((text or "")[:200])
                feedback = (f"\n\nYour previous reply was rejected: {e} "
                            f"Choose exactly one move from the legal move list above.")
        raise Forfeit(f"{self.name} gave no legal move in {MAX_ATTEMPTS} tries")


class ClaudeAgent(LLMAgent):
    provider = "anthropic"

    def __init__(self, model="claude-opus-5-5", name="Claude Opus 5.5", price_in=4.0, price_out=20.0, **kw):
        super().__init__(name, model, price_in, price_out, **kw)
        import anthropic
        self.client = anthropic.Anthropic(max_retries=5)   # credentials: ANTHROPIC_API_KEY or `ant auth login`

    def _call(self, system, prompt):
        # Streaming avoids HTTP timeouts on long thinking. No server-side fallback: every move comes
        # from this model, and a refusal counts as a rejected attempt (like an illegal move).
        with self.client.messages.stream(
            model=self.model,
            max_tokens=64000,
            system=system,
            messages=[{"role": "user", "content": prompt}],
            output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": MOVE_SCHEMA}},
        ) as stream:
            msg = stream.get_final_message()
        if msg.stop_reason == "refusal":
            cat = msg.stop_details.category if msg.stop_details else None
            text = ""
            extra = {"refusal": str(cat)}
        else:
            text = next((b.text for b in msg.content if b.type == "text"), "")
            extra = {}
        extra["served_by"] = msg.model
        return text, msg.usage.input_tokens, msg.usage.output_tokens, extra


class OpenAIAgent(LLMAgent):
    provider = "openai"

    def __init__(self, model="gpt-5.6-sol", name="GPT-5.6 Sol", price_in=5.0, price_out=30.0, **kw):
        super().__init__(name, model, price_in, price_out, **kw)
        import openai
        key = os.environ.get("OPENAI_API_KEY") or _keys().get("OPENAI-KEY")
        self.client = openai.OpenAI(api_key=key, max_retries=5, timeout=1200)

    def _call(self, system, prompt):
        r = self.client.responses.create(
            model=self.model,
            instructions=system,
            input=prompt,
            reasoning={"effort": self.effort},
            text={"format": {"type": "json_schema", "name": "chess_move", "schema": MOVE_SCHEMA, "strict": True}},
            max_output_tokens=64000,
            store=False,
        )
        # output_tokens includes reasoning tokens, which are billed as output
        return r.output_text, r.usage.input_tokens, r.usage.output_tokens, {"served_by": r.model}


class GeminiAgent(LLMAgent):
    provider = "google"

    def __init__(self, model="gemini-4-carbon", name="Gemini 4 Carbon", price_in=4.0, price_out=20.0, **kw):
        super().__init__(name, model, price_in, price_out, **kw)
        from google import genai
        key = os.environ.get("GEMINI_API_KEY") or _keys().get("GEMINI-KEY")
        self.client = genai.Client(api_key=key)

    def _call(self, system, prompt):
        from google.genai import types
        r = self.client.models.generate_content(
            model=self.model,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=system,
                response_mime_type="application/json",
                response_json_schema=MOVE_SCHEMA,
                thinking_config=types.ThinkingConfig(thinking_level=types.ThinkingLevel(self.effort.upper())),
                max_output_tokens=64000,
            ),
        )
        u = r.usage_metadata
        out = (u.candidates_token_count or 0) + (u.thoughts_token_count or 0)   # thinking is billed as output
        return r.text or "", u.prompt_token_count or 0, out, {"served_by": r.model_version or self.model}


class StockfishAgent:
    provider = "stockfish"

    def __init__(self, path="stockfish", think_time=1.0, threads=None, hash_mb=512, name="Stockfish 19"):
        self.name, self.model, self.think_time = name, "stockfish", think_time
        self.engine = chess.engine.SimpleEngine.popen_uci(path)
        self.engine.configure({"Threads": threads or max(1, (os.cpu_count() or 2) - 2), "Hash": hash_mb})

    def info(self):
        return dict(name=self.name, provider=self.provider, model=self.engine.id.get("name", "Stockfish"),
                    strength="full", think_time_s=self.think_time)

    def choose_move(self, board):
        t0 = time.time()
        res = self.engine.play(board, chess.engine.Limit(time=self.think_time), info=chess.engine.INFO_SCORE)
        score = res.info.get("score")
        comment = "Engine move."
        meta = dict(agent=self.name, model="stockfish", seconds=round(time.time() - t0, 1), cost_usd=0.0)
        if score is not None:
            w = score.white()
            if w.is_mate():
                comment = f"Engine eval: mate in {abs(w.mate())} for {'White' if w.mate() > 0 else 'Black'}."
            else:
                comment = f"Engine eval: {w.score() / 100:+.2f} (White's view)."
            meta["eval_white_cp"] = w.score(mate_score=100000)
        return Decision(res.move, comment, meta)

    def close(self):
        self.engine.quit()


AGENTS = {
    "claude": ClaudeAgent,
    "openai": OpenAIAgent,
    "gemini": GeminiAgent,
    "stockfish": StockfishAgent,
    # one tier down from the flagships above
    "terra": functools.partial(OpenAIAgent, model="gpt-5.6-terra", name="GPT-5.6 Terra", price_in=2.0, price_out=12.0),
    "neon": functools.partial(GeminiAgent, model="gemini-4-neon", name="Gemini 4 Neon", price_in=3.0, price_out=15.0),
}
