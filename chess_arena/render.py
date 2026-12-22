"""Frame rendering: python-chess SVG board -> PNG (cairosvg), plus header/footer text (Pillow)."""
from io import BytesIO

import cairosvg
import chess
import chess.svg
from PIL import Image, ImageDraw, ImageFont

BOARD_PX = 640
BAR_PX = 56          # player bar above and below the board
FOOTER_PX = 72
FRAME_W, FRAME_H = BOARD_PX, BAR_PX + BOARD_PX + BAR_PX + FOOTER_PX
BG = (24, 24, 27)
FG = (240, 240, 240)
MUTED = (160, 160, 170)
BOARD_COLORS = {
    "square light": "#eeeed2",
    "square dark": "#769656",
    "square light lastmove": "#f6f669",
    "square dark lastmove": "#baca2b",
    "margin": "#18181b",
    "coord": "#d4d4d8",
}


def _font(size, bold=False):
    candidates = [
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf" if bold else "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
    ]
    for p in candidates:
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            pass
    return ImageFont.load_default(size=size)


F_TITLE, F_MOVE, F_SMALL = _font(22, bold=True), _font(26, bold=True), _font(16)


def render_board(board, lastmove=None, flipped=False):
    check_sq = board.king(board.turn) if board.is_check() else None
    svg = chess.svg.board(board, lastmove=lastmove, check=check_sq, orientation=not flipped,
                          size=BOARD_PX, colors=BOARD_COLORS, coordinates=True)
    png = cairosvg.svg2png(bytestring=svg.encode(), output_width=BOARD_PX, output_height=BOARD_PX)
    return Image.open(BytesIO(png)).convert("RGB")


def _fit(draw, text, font, max_w):
    if draw.textlength(text, font=font) <= max_w:
        return text
    while text and draw.textlength(text + "…", font=font) > max_w:
        text = text[:-1]
    return text + "…"


SCORES = {"1-0": ("1", "0"), "0-1": ("0", "1"), "1/2-1/2": ("\u00BD", "\u00BD")}
WIN = (246, 211, 101)
BAR_BG = (35, 35, 39)
CHIP_BG = {"white": (58, 58, 64), "black": (212, 212, 216)}     # contrast for each king
TAG = {"white": ((240, 240, 240), (24, 24, 27), None),           # fill, text, outline
       "black": ((10, 10, 12), (240, 240, 240), (90, 90, 98))}
F_TAG = _font(15, bold=True)
F_SCORE = _font(28, bold=True)
_KINGS = {}


def king_svg(color, size=40):
    """The board's own king art, as an SVG string ("white" or "black")."""
    return chess.svg.piece(chess.Piece(chess.KING, color == "white"), size=size)


def _king(color, size):
    key = (color, size)
    if key not in _KINGS:
        png = cairosvg.svg2png(bytestring=king_svg(color, size).encode(), output_width=size, output_height=size)
        _KINGS[key] = Image.open(BytesIO(png)).convert("RGBA")
    return _KINGS[key]


def _player_bar(img, y, color, name, score, other_score):
    d = ImageDraw.Draw(img)
    W, H = FRAME_W, BAR_PX
    d.rectangle([0, y, W, y + H - 1], fill=BAR_BG)
    # king chip
    chip = 40
    cy = y + (H - chip) // 2
    d.rounded_rectangle([12, cy, 12 + chip, cy + chip], radius=6, fill=CHIP_BG[color])
    k = _king(color, chip - 4)
    img.paste(k, (14, cy + 2), k)
    # colour tag on the right, like chess.com's clock box
    fill, text, outline = TAG[color]
    label = color.upper()
    tw = int(d.textlength(label, font=F_TAG)) + 24
    tx1, ty0 = W - 12, y + 12
    d.rounded_rectangle([tx1 - tw, ty0, tx1, y + H - 12], radius=5, fill=fill,
                        outline=outline, width=1 if outline else 0)
    d.text((tx1 - tw / 2, y + H // 2), label, font=F_TAG, fill=text, anchor="mm")
    # score (once finished), then the name
    right = tx1 - tw - 14
    if score is not None:
        sc_fill = WIN if score == "1" else MUTED if score == "0" else FG
        d.text((right, y + H // 2), score, font=F_SCORE, fill=sc_fill, anchor="rm")
        right -= 34
    name_fill = WIN if score == "1" else MUTED if score == "0" else FG
    x0 = 12 + chip + 12
    d.text((x0, y + H // 2), _fit(d, name, F_TITLE, right - x0), font=F_TITLE, fill=name_fill, anchor="lm")


def render_frame(board, white, black, move_label, comment="", lastmove=None, flipped=False, result=None):
    """Player bars above and below the board: each player sits on the same side of the board as
    their pieces. Once the game has a result, each bar shows that player's score; the winner is gold."""
    img = Image.new("RGB", (FRAME_W, FRAME_H), BG)
    ws, bs = SCORES.get(result, (None, None))
    top, bottom = ("white", white, ws, bs), ("black", black, bs, ws)
    if not flipped:
        top, bottom = bottom, top          # normal view: Black at the top, White at the bottom
    _player_bar(img, 0, *top)
    img.paste(render_board(board, lastmove, flipped), (0, BAR_PX))
    _player_bar(img, BAR_PX + BOARD_PX, *bottom)
    # footer: move + comment
    d = ImageDraw.Draw(img)
    y0 = BAR_PX + BOARD_PX + BAR_PX
    d.text((16, y0 + 24), _fit(d, move_label, F_MOVE, FRAME_W - 32), font=F_MOVE, fill=FG, anchor="lm")
    if comment:
        d.text((16, y0 + 54), _fit(d, comment, F_SMALL, FRAME_W - 32), font=F_SMALL, fill=MUTED, anchor="lm")
    return img
