# -*- coding: utf-8 -*-
"""
JB-18 opening knowledge + game memory (D-32, D-33).

Opening knowledge
  jb18_openings.json is built from the Lichess "chess-openings" list (3,865 named lines, CC0):
      python jb18_book.py --build a.tsv b.tsv c.tsv d.tsv e.tsv
  JB-18 KNOWS every line but is not a book-follower. Each move he either walks a known line in
  his own taste (sharp gambits on Fischer days, quiet systems on Carlsen days, rare sidelines on
  Sindarov days), or leaves theory on purpose with his own move. A book move is only played when
  his own calculation agrees it is sound.

Game memory (learning from every game)
  jb18_memory.json keeps, per position:
    * opening statistics: how each of his opening moves scored for him (results inferred from the
      final position or his last evaluation, because UCI does not report results);
    * lessons: a move he played after which his own evaluation fell by >= 150 cp within his next
      two moves. Next time he reaches that exact position the move carries a penalty, so every
      game he loses that way makes him harder to beat the same way.
"""
from __future__ import annotations

import json
import math
import os
import sys
import threading

import chess

HERE = os.path.dirname(os.path.abspath(__file__))
BOOK_FILE = os.path.join(HERE, "jb18_openings.json")
MEMORY_FILE = os.path.join(HERE, "jb18_memory.json")

SHARP_WORDS = ("gambit", "attack", "counterattack", "countergambit", "storm", "sacrifice", "rapid", "aggressive",
               "fianchetto attack", "wing gambit", "fried liver", "traxler", "muzio", "latvian")
SOLID_WORDS = ("defense", "system", "variation", "classical", "main line", "closed", "exchange", "quiet",
               "london", "colle", "torre", "catalan", "berlin", "caro-kann", "slav", "queen's gambit declined")


def key_of(b):
    """Position key without move counters (transpositions share knowledge)."""
    return b.epd()


# ---------------------------------------------------------------------------
# Building the opening file
# ---------------------------------------------------------------------------
def build(tsv_paths, out=BOOK_FILE):
    tree = {}
    lines = 0
    for p in tsv_paths:
        with open(p, encoding="utf-8") as fh:
            next(fh)
            for row in fh:
                parts = row.rstrip("\n").split("\t")
                if len(parts) < 3:
                    continue
                eco, name, pgn = parts[0], parts[1], parts[2]
                b = chess.Board()
                toks = [t for t in pgn.split() if not t.endswith(".")]
                ok = True
                for san in toks:
                    try:
                        mv = b.parse_san(san)
                    except ValueError:
                        ok = False
                        break
                    k = key_of(b)
                    node = tree.setdefault(k, {})
                    ent = node.setdefault(mv.uci(), {"n": 0, "name": name, "eco": eco, "depth": 99, "sharp": 0})
                    ent["n"] += 1
                    lname = name.lower()
                    if any(w in lname for w in SHARP_WORDS):
                        ent["sharp"] += 1
                    # the shortest line through this move names it
                    if len(b.move_stack) < ent["depth"]:
                        ent["depth"] = len(b.move_stack)
                        ent["name"], ent["eco"] = name, eco
                    b.push(mv)
                if ok:
                    lines += 1
                    # name the position reached by the full line
                    fin = tree.setdefault("@names", {})
                    fin[key_of(b)] = [eco, name]
    with open(out, "w", encoding="utf-8") as fh:
        json.dump({"source": "lichess-org/chess-openings (CC0)", "lines": lines, "tree": tree}, fh,
                  separators=(",", ":"))
    return lines, len(tree)


# ---------------------------------------------------------------------------
# Runtime
# ---------------------------------------------------------------------------
class Book:
    def __init__(self, path=BOOK_FILE):
        self.tree = {}
        self.names = {}
        self.lines = 0
        if os.path.isfile(path):
            try:
                with open(path, encoding="utf-8") as fh:
                    d = json.load(fh)
                self.tree = d.get("tree", {})
                self.names = self.tree.pop("@names", {})
                self.lines = d.get("lines", 0)
            except Exception:
                self.tree = {}

    def moves(self, b):
        """{uci: entry} of known theory moves in this position."""
        return self.tree.get(key_of(b), {})

    def name_of(self, b):
        """Name of the deepest known opening along the game so far."""
        work = b.copy()
        while True:
            nm = self.names.get(key_of(work))
            if nm:
                return nm
            if not work.move_stack:
                return None
            work.pop()

    def in_theory(self, b):
        return key_of(b) in self.tree


def style_scores(entries, alpha, rng, stats):
    """Personality taste for each known move. alpha = (Fischer, Carlsen, Sindarov) mood weights.
    Fischer -> sharp/forcing lines; Carlsen -> solid, popular, flexible; Sindarov -> rare sidelines."""
    if not entries:
        return {}
    nmax = max(e["n"] for e in entries.values())
    out = {}
    for uci, e in entries.items():
        pop = math.log(1 + e["n"]) / math.log(1 + nmax)          # 0..1 how mainstream
        sharp = min(1.0, e.get("sharp", 0) / max(1, e["n"]) * 2.0)  # share of sharp lines below it
        name = e.get("name", "").lower()
        solid = 1.0 if any(w in name for w in SOLID_WORDS) else 0.4
        rare = 1.0 - pop
        # soundness first (what strong players trust), then his mood decides the flavour
        taste = 0.9 * pop + alpha[0] * 0.6 * sharp + alpha[1] * 0.4 * solid + alpha[2] * 0.45 * rare
        learned = 0.0
        st = stats.get(uci) if stats else None
        if st and st["n"] > 0:  # experience: how this move has scored for him (shrunk to 0.5)
            learned = ((st["s"] + 1.0) / (st["n"] + 2.0) - 0.5) * 2.0
        out[uci] = taste + 0.8 * learned + rng.gauss(0, 0.15)
    return out


class Memory:
    """Learning store; small JSON file next to the engine. Thread-safe enough for one engine."""

    def __init__(self, path=MEMORY_FILE):
        self.path = path
        self.lock = threading.Lock()
        self.data = {"games": 0, "opening": {}, "lessons": {}, "results": {"win": 0, "draw": 0, "loss": 0}}
        if os.path.isfile(path):
            try:
                with open(path, encoding="utf-8") as fh:
                    d = json.load(fh)
                for k in self.data:
                    if k in d:
                        self.data[k] = d[k]
            except Exception:
                pass
        self.game = []   # this game's own decisions: (key, uci, value_cp, ply, in_book)

    def opening_stats(self, b):
        return self.data["opening"].get(key_of(b), {})

    def lesson_penalty(self, b, uci):
        les = self.data["lessons"].get(key_of(b))
        if not les or uci not in les:
            return 0.0
        return float(les[uci])

    def record(self, b, move, value_cp, in_book):
        self.game.append((key_of(b), move.uci(), float(value_cp), b.ply(), bool(in_book), b.turn))

    def finish(self, final_board, me):
        """Close the game: infer the result, update opening stats and lessons, save."""
        # only his own side's decisions (one engine may have played both colours)
        self.game = [x for x in self.game if x[5] == me]
        if not self.game:
            return None
        res = None
        if final_board is not None and final_board.is_checkmate():
            res = 0.0 if final_board.turn == me else 1.0
        elif final_board is not None and (final_board.is_stalemate() or final_board.is_insufficient_material()
                                          or final_board.can_claim_draw()):
            res = 0.5
        if res is None:
            last = self.game[-1][2]
            res = 1.0 if last >= 300 else (0.0 if last <= -300 else 0.5)
        with self.lock:
            if os.path.isfile(self.path):  # merge with what other engine copies saved meanwhile
                try:
                    with open(self.path, encoding="utf-8") as fh:
                        disk = json.load(fh)
                    for k in self.data:
                        if k in disk:
                            self.data[k] = disk[k]
                except Exception:
                    pass
            d = self.data
            d["games"] += 1
            d["results"][{1.0: "win", 0.5: "draw", 0.0: "loss"}[res]] += 1
            for k, uci, _v, ply, in_book, _c in self.game:
                if ply > 30:
                    break
                node = d["opening"].setdefault(k, {})
                st = node.setdefault(uci, {"n": 0, "s": 0.0})
                st["n"] += 1
                st["s"] += res
            # lessons: own evaluation collapsed within his next two moves
            g = self.game
            for i in range(len(g) - 1):
                k, uci, v, _p, _b, _c = g[i]
                later = [x[2] for x in g[i + 1:i + 3]]
                if not later or abs(v) >= 2000:
                    continue
                drop = v - min(later)
                if drop >= 150:
                    les = d["lessons"].setdefault(k, {})
                    les[uci] = min(600.0, les.get(uci, 0.0) + 0.5 * drop)
            self.game = []
            self.save()
        return res

    def save(self):
        tmp = self.path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(self.data, fh, separators=(",", ":"))
            os.replace(tmp, self.path)
        except Exception:
            pass


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--build":
        n, k = build(sys.argv[2:])
        print("built %d lines, %d positions -> %s" % (n, k, BOOK_FILE))
    else:
        print(__doc__)
