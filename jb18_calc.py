# -*- coding: utf-8 -*-
"""
JB-18 Human Calculation layer (D-31).

How a club player actually thinks: look at the candidate moves, then calculate the
forcing lines - "if I go here, what does he capture / check / threaten, and what then?" -
until the position goes quiet. No neural network, no external engine; plain Python.

  * Evaluation: tapered material + piece-square tables (the public PeSTO values,
    Ronald Friederich, Chess Programming Wiki) plus a small pawn-structure term.
  * Calculation: iterative deepening, alpha-beta over legal moves to a human depth
    set by Target_ELO, check extension, then a capture-only "quiet-down" search
    (quiescence) that skips captures losing material by SEE.
  * Threshold multi-line: every root move is scored down to (best - window), so the
    Stage-1 tolerance window and the human blink still see honest values for all
    near-best moves.
  * Time: bounded by a deadline and by the UCI stop flag; the last finished depth is used.
"""
from __future__ import annotations

import time

import chess

P, N, B, R, Q, K = chess.PAWN, chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN, chess.KING
WHITE, BLACK = chess.WHITE, chess.BLACK
scan = chess.scan_forward
popcount = chess.popcount
MATE = 30000
INF = 10 ** 6

MG_VAL = [0, 82, 337, 365, 477, 1025, 0]
EG_VAL = [0, 94, 281, 297, 512, 936, 0]
PHASE_INC = [0, 0, 1, 1, 2, 4, 0]
SEE_VAL = [0, 100, 320, 330, 500, 900, 20000]

# Tables are written rank 8 first (a8..h8, ..., a1..h1), White's point of view.
_MG = {
    P: [0, 0, 0, 0, 0, 0, 0, 0, 98, 134, 61, 95, 68, 126, 34, -11, -6, 7, 26, 31, 65, 56, 25, -20,
        -14, 13, 6, 21, 23, 12, 17, -23, -27, -2, -5, 12, 17, 6, 10, -25, -26, -4, -4, -10, 3, 3, 33, -12,
        -35, -1, -20, -23, -15, 24, 38, -22, 0, 0, 0, 0, 0, 0, 0, 0],
    N: [-167, -89, -34, -49, 61, -97, -15, -107, -73, -41, 72, 36, 23, 62, 7, -17, -47, 60, 37, 65, 84, 129, 73, 44,
        -9, 17, 19, 53, 37, 69, 18, 22, -13, 4, 16, 13, 28, 19, 21, -8, -23, -9, 12, 10, 19, 17, 25, -16,
        -29, -53, -12, -3, -1, 18, -14, -19, -105, -21, -58, -33, -17, -28, -19, -23],
    B: [-29, 4, -82, -37, -25, -42, 7, -8, -26, 16, -18, -13, 30, 59, 18, -47, -16, 37, 43, 40, 35, 50, 37, -2,
        -4, 5, 19, 50, 37, 37, 7, -2, -6, 13, 13, 26, 34, 12, 10, 4, 0, 15, 15, 15, 14, 27, 18, 10,
        4, 15, 16, 0, 7, 21, 33, 1, -33, -3, -14, -21, -13, -12, -39, -21],
    R: [32, 42, 32, 51, 63, 9, 31, 43, 27, 32, 58, 62, 80, 67, 26, 44, -5, 19, 26, 36, 17, 45, 61, 16,
        -24, -11, 7, 26, 24, 35, -8, -20, -36, -26, -12, -1, 9, -7, 6, -23, -45, -25, -16, -17, 3, 0, -5, -33,
        -44, -16, -20, -9, -1, 11, -6, -71, -19, -13, 1, 17, 16, 7, -37, -26],
    Q: [-28, 0, 29, 12, 59, 44, 43, 45, -24, -39, -5, 1, -16, 57, 28, 54, -13, -17, 7, 8, 29, 56, 47, 57,
        -27, -27, -16, -16, -1, 17, -2, 1, -9, -26, -9, -10, -2, -4, 3, -3, -14, 2, -11, -2, -5, 2, 14, 5,
        -35, -8, 11, 2, 8, 15, -3, 1, -1, -18, -9, 10, -15, -25, -31, -50],
    K: [-65, 23, 16, -15, -56, -34, 2, 13, 29, -1, -20, -7, -8, -4, -38, -29, -9, 24, 2, -16, -20, 6, 22, -22,
        -17, -20, -12, -27, -30, -25, -14, -36, -49, -1, -27, -39, -46, -44, -33, -51, -14, -14, -22, -46, -44, -30, -15, -27,
        1, 7, -8, -64, -43, -16, 9, 8, -15, 36, 12, -54, 8, -28, 24, 14],
}
_EG = {
    P: [0, 0, 0, 0, 0, 0, 0, 0, 178, 173, 158, 134, 147, 132, 165, 187, 94, 100, 85, 67, 56, 53, 82, 84,
        32, 24, 13, 5, -2, 4, 17, 17, 13, 9, -3, -7, -7, -8, 3, -1, 4, 7, -6, 1, 0, -5, -1, -8,
        13, 8, 8, 10, 13, 0, 2, -7, 0, 0, 0, 0, 0, 0, 0, 0],
    N: [-58, -38, -13, -28, -31, -27, -63, -99, -25, -8, -25, -2, -9, -25, -24, -52, -24, -20, 10, 9, -1, -9, -19, -41,
        -17, 3, 22, 22, 22, 11, 8, -18, -18, -6, 16, 25, 16, 17, 4, -18, -23, -3, -1, 15, 10, -3, -20, -22,
        -42, -20, -10, -5, -2, -20, -23, -44, -29, -51, -23, -15, -22, -18, -50, -64],
    B: [-14, -21, -11, -8, -7, -9, -17, -24, -8, -4, 7, -12, -3, -13, -4, -14, 2, -8, 0, -1, -2, 6, 0, 4,
        -3, 9, 12, 9, 14, 10, 3, 2, -6, 3, 13, 19, 7, 10, -3, -9, -12, -3, 8, 10, 13, 3, -7, -15,
        -14, -18, -7, -1, 4, -9, -15, -27, -23, -9, -23, -5, -9, -16, -5, -17],
    R: [13, 10, 18, 15, 12, 12, 8, 5, 11, 13, 13, 11, -3, 3, 8, 3, 7, 7, 7, 5, 4, -3, -5, -3,
        4, 3, 13, 1, 2, 1, -1, 2, 3, 5, 8, 4, -5, -6, -8, -11, -4, 0, -5, -1, -7, -12, -8, -16,
        -6, -6, 0, 2, -9, -9, -11, -3, -9, 2, 3, -1, -5, -13, 4, -20],
    Q: [-9, 22, 22, 27, 27, 19, 10, 20, -17, 20, 32, 41, 58, 25, 30, 0, -20, 6, 9, 49, 47, 35, 19, 9,
        3, 22, 24, 45, 57, 40, 57, 36, -18, 28, 19, 47, 31, 34, 39, 23, -16, -27, 15, 6, 9, 17, 10, 5,
        -22, -23, -30, -16, -16, -23, -36, -32, -33, -28, -22, -43, -5, -32, -20, -41],
    K: [-74, -35, -18, -18, -11, 15, 4, -17, -12, 17, 14, 17, 17, 38, 23, 11, 10, 17, 23, 15, 20, 45, 44, 13,
        -8, 22, 24, 27, 26, 33, 26, 3, -18, -4, 21, 24, 27, 23, 9, -11, -19, -3, 11, 21, 23, 16, 7, -9,
        -27, -11, 4, 13, 14, 4, -5, -17, -53, -34, -21, -11, -28, -14, -24, -43],
}
# Pre-combined tables indexed [color][piece][python-chess square] (a1 = 0).
MG = {c: {pt: [0] * 64 for pt in range(1, 7)} for c in (WHITE, BLACK)}
EG = {c: {pt: [0] * 64 for pt in range(1, 7)} for c in (WHITE, BLACK)}
for _pt in range(1, 7):
    for _sq in range(64):
        MG[WHITE][_pt][_sq] = MG_VAL[_pt] + _MG[_pt][_sq ^ 56]
        EG[WHITE][_pt][_sq] = EG_VAL[_pt] + _EG[_pt][_sq ^ 56]
        MG[BLACK][_pt][_sq] = MG_VAL[_pt] + _MG[_pt][_sq]
        EG[BLACK][_pt][_sq] = EG_VAL[_pt] + _EG[_pt][_sq]

FILES = chess.BB_FILES


def evaluate(b):
    """Static evaluation in cp from the side to move's point of view."""
    mg = [0, 0]
    eg = [0, 0]
    phase = 0
    for color in (WHITE, BLACK):
        ci = 0 if color == WHITE else 1
        occ = b.occupied_co[color]
        mt, et = MG[color], EG[color]
        for pt in range(1, 7):
            mask = b.pieces_mask(pt, color) if pt != K else (b.kings & occ)
            if not mask:
                continue
            tm, te = mt[pt], et[pt]
            for sq in scan(mask):
                mg[ci] += tm[sq]
                eg[ci] += te[sq]
                phase += PHASE_INC[pt]
        # pawn structure: doubled and isolated pawns, bishop pair
        pawns = b.pawns & occ
        cnt = [popcount(pawns & FILES[f]) for f in range(8)]
        for f in range(8):
            c_ = cnt[f]
            if not c_:
                continue
            if c_ > 1:
                mg[ci] -= 10 * (c_ - 1)
                eg[ci] -= 20 * (c_ - 1)
            if (f == 0 or not cnt[f - 1]) and (f == 7 or not cnt[f + 1]):
                mg[ci] -= 10 * c_
                eg[ci] -= 15 * c_
        if popcount(b.bishops & occ) >= 2:
            mg[ci] += 25
            eg[ci] += 45
    ph = min(phase, 24)
    s = ((mg[0] - mg[1]) * ph + (eg[0] - eg[1]) * (24 - ph)) // 24
    s = s if b.turn == WHITE else -s
    return s + 10  # small side-to-move tempo


def _see(b, move, see_fn):
    try:
        return see_fn(b, move)
    except Exception:
        return 0


class Timeout(Exception):
    pass


class HumanCalc:
    """Selective, depth-limited calculation. One instance per move decision."""

    def __init__(self, deadline, stop_ev=None, see_fn=None, max_ply=24):
        self.deadline = deadline
        self.stop_ev = stop_ev
        self.see_fn = see_fn
        self.nodes = 0
        self.max_ply = max_ply
        self.tt = {}
        self.killers = [[None, None] for _ in range(64)]
        self.history = {}
        self.seldepth = 0

    def _tick(self):
        self.nodes += 1
        if (self.nodes & 255) == 0:
            if time.perf_counter() > self.deadline or (self.stop_ev is not None and self.stop_ev.is_set()):
                raise Timeout()

    # --- move ordering ---------------------------------------------------------
    def _order(self, b, moves, tt_move, ply):
        k0, k1 = self.killers[ply] if ply < 64 else (None, None)
        hist = self.history
        scored = []
        for m in moves:
            if m == tt_move:
                s = 10 ** 7
            elif b.is_capture(m):
                victim = b.piece_type_at(m.to_square) or P
                attacker = b.piece_type_at(m.from_square) or P
                s = 10 ** 6 + 10 * SEE_VAL[victim] - SEE_VAL[attacker] // 10
            elif m.promotion:
                s = 9 * 10 ** 5 + m.promotion
            elif m == k0:
                s = 8 * 10 ** 5
            elif m == k1:
                s = 7 * 10 ** 5
            else:
                s = hist.get((b.turn, m.from_square, m.to_square), 0)
            scored.append((s, m))
        scored.sort(key=lambda x: -x[0])
        return [m for _, m in scored]

    # --- quiescence: calculate captures until the position is quiet ---------------
    def qsearch(self, b, alpha, beta, ply):
        self._tick()
        if ply > self.seldepth:
            self.seldepth = ply
        if b.is_check():
            moves = list(b.legal_moves)
            if not moves:
                return -MATE + ply
            if ply >= self.max_ply:
                return evaluate(b)
            best = -INF
            for m in self._order(b, moves, None, ply):
                b.push(m)
                s = -self.qsearch(b, -beta, -alpha, ply + 1)
                b.pop()
                if s > best:
                    best = s
                    if s > alpha:
                        alpha = s
                        if s >= beta:
                            break
            return best
        stand = evaluate(b)
        if stand >= beta or ply >= self.max_ply:
            return stand
        if stand > alpha:
            alpha = stand
        best = stand
        caps = []
        for m in b.generate_legal_captures():
            victim = b.piece_type_at(m.to_square) or P
            if stand + SEE_VAL[victim] + 200 < alpha and not m.promotion:
                continue  # delta pruning: even winning this cannot help
            attacker = b.piece_type_at(m.from_square)
            if SEE_VAL[attacker] > SEE_VAL[victim] and self.see_fn and _see(b, m, self.see_fn) < 0:
                continue  # losing capture by static exchange
            caps.append((10 * SEE_VAL[victim] - SEE_VAL[attacker] // 10, m))
        seventh = chess.BB_RANK_7 if b.turn == WHITE else chess.BB_RANK_2
        pmask = b.pawns & b.occupied_co[b.turn] & seventh
        if pmask:
            for m in b.generate_legal_moves(from_mask=pmask, to_mask=~b.occupied & chess.BB_ALL):
                if m.promotion == Q:
                    caps.append((8000, m))
        caps.sort(key=lambda x: -x[0])
        for _, m in caps:
            b.push(m)
            s = -self.qsearch(b, -beta, -alpha, ply + 1)
            b.pop()
            if s > best:
                best = s
                if s > alpha:
                    alpha = s
                    if s >= beta:
                        break
        return best

    # --- main calculation -----------------------------------------------------------
    def search(self, b, depth, alpha, beta, ply):
        self._tick()
        if b.halfmove_clock >= 100:
            return 0
        if b.halfmove_clock >= 4 and b.is_repetition(2):
            return 0
        if b.is_insufficient_material():
            return 0
        in_check = b.is_check()
        if in_check and ply < self.max_ply:
            depth += 1
        if depth <= 0:
            return self.qsearch(b, alpha, beta, ply)
        key = b._transposition_key()
        ent = self.tt.get(key)
        tt_move = None
        if ent is not None:
            e_depth, e_flag, e_val, e_move = ent
            tt_move = e_move
            if e_depth >= depth:
                if e_flag == 0:
                    return e_val
                if e_flag == 1 and e_val >= beta:
                    return e_val
                if e_flag == -1 and e_val <= alpha:
                    return e_val
        moves = list(b.legal_moves)
        if not moves:
            return -MATE + ply if in_check else 0
        # futility: at the last ply, quiet moves cannot rescue a hopeless static score
        futile = False
        if depth == 1 and not in_check and abs(alpha) < MATE - 100:
            if evaluate(b) + 150 <= alpha:
                futile = True
        a0 = alpha
        best, best_move = -INF, None
        for i, m in enumerate(self._order(b, moves, tt_move, ply)):
            quiet = not b.is_capture(m) and not m.promotion
            if futile and quiet and i > 0 and not b.gives_check(m):
                continue
            b.push(m)
            if i == 0:
                s = -self.search(b, depth - 1, -beta, -alpha, ply + 1)
            else:
                s = -self.search(b, depth - 1, -alpha - 1, -alpha, ply + 1)
                if alpha < s < beta:
                    s = -self.search(b, depth - 1, -beta, -alpha, ply + 1)
            b.pop()
            if s > best:
                best, best_move = s, m
                if s > alpha:
                    alpha = s
                    if s >= beta:
                        if quiet and ply < 64:
                            kl = self.killers[ply]
                            if kl[0] != m:
                                kl[1] = kl[0]
                                kl[0] = m
                            hk = (b.turn, m.from_square, m.to_square)
                            self.history[hk] = self.history.get(hk, 0) + depth * depth
                        break
        if best_move is None:  # all moves pruned
            return evaluate(b) if not in_check else -MATE + ply
        flag = 1 if best >= beta else (0 if best > a0 else -1)
        self.tt[key] = (depth, flag, best, best_move)
        return best

    def root(self, b, moves, order, max_depth, window):
        """Score every root move down to (best - window). Returns (scores, depth_done)."""
        scores, done = {}, 0
        order = list(order)
        for d in range(1, max_depth + 1):
            cur = {}
            best = -INF
            try:
                for i, m in enumerate(order):
                    floor = best - window if best > -INF else -INF
                    b.push(m)
                    if b.is_checkmate():
                        s = MATE - 1
                    elif i == 0:
                        s = -self.search(b, d - 1, -INF, INF, 1)
                    else:
                        s = -self.search(b, d - 1, -INF, -floor, 1)
                    b.pop()
                    cur[m] = s
                    if s > best:
                        best = s
            except Timeout:
                # unwind the board to the root
                while len(b.move_stack) > self._root_len:
                    b.pop()
                # keep finished moves of this depth only if the previous best was re-searched
                if order and order[0] in cur and done:
                    for m in cur:
                        scores[m] = cur[m]
                break
            scores, done = cur, d
            order = sorted(order, key=lambda m: -scores[m])
            if abs(best) >= MATE - 100:
                break
        return scores, done

    def run(self, b, moves, order, max_depth, window):
        self._root_len = len(b.move_stack)
        return self.root(b, moves, order, max_depth, window)
