"""Maze generation on a cylinder.

The maze lives on a grid of ``rows`` x ``cols`` cells that wraps around
horizontally (the circumference of the tube).  Row 0 is the bottom of the
maze (next to the base of the body, where the cap is fully closed) and row
``rows - 1`` is the top, where the exit leads out over the rim.

Only one *sector* is generated.  When the tube has several nubs, the sector
is repeated around the circumference so that every nub sees an identical
maze and they all travel in lock-step.

Passages are stored as two boolean arrays:

* ``h_open[r, c]`` - passage between cell (r, c) and (r, (c + 1) % cols)
* ``v_open[r, c]`` - passage between cell (r, c) and (r + 1, c)

Only ``random.Random.random()`` is used so that a seed reproduces the same
maze on any Python version.
"""

from __future__ import annotations

import random
from collections import deque
from dataclasses import dataclass, field

import numpy as np

ALGORITHMS = {
    "backtracker": "Recursive backtracker",
    "prim": "Prim",
    "kruskal": "Kruskal",
    "wilson": "Wilson",
}

ALGORITHM_TIPS = {
    "backtracker": "Long winding corridors with few dead ends - long solutions.",
    "prim": "Many short dead ends branching off everywhere.",
    "kruskal": "Balanced mix of corridors and branches.",
    "wilson": "Unbiased (uniform) maze - every possible maze equally likely.",
}


@dataclass
class Maze:
    rows: int
    cols: int
    h_open: np.ndarray
    v_open: np.ndarray
    home: int = 0           # column of the home (closed) cell in row 0
    entry: int = 0          # column of the exit cell in the top row
    solution: list = field(default_factory=list)   # [(r, c), ...] home -> exit
    moves: list = field(default_factory=list)      # [(dc, dr), ...] per step
    h_phys: np.ndarray | None = None               # physical grooves (coupled mode only)
    v_phys: np.ndarray | None = None               # physical grooves (coupled mode only)
    nub_offsets: tuple[int, ...] = (0,)            # column offsets of the nubs

    def is_coupled(self) -> bool:
        return self.h_phys is not None and len(self.nub_offsets) > 1

    # ------------------------------------------------------------------ graph
    def neighbours(self, r: int, c: int):
        """Yield (nr, nc, dc, dr) for every open passage out of (r, c)."""
        cols = self.cols
        if cols > 1:
            if self.h_open[r, c]:
                yield r, (c + 1) % cols, +1, 0
            if self.h_open[r, (c - 1) % cols]:
                yield r, (c - 1) % cols, -1, 0
        if r + 1 < self.rows and self.v_open[r, c]:
            yield r + 1, c, 0, +1
        if r > 0 and self.v_open[r - 1, c]:
            yield r - 1, c, 0, -1

    def bfs(self, start):
        """Breadth-first search; returns (dist array, parent dict)."""
        dist = np.full((self.rows, self.cols), -1, dtype=int)
        parent = {}
        sr, sc = start
        dist[sr, sc] = 0
        q = deque([start])
        while q:
            r, c = q.popleft()
            for nr, nc, dc, dr in self.neighbours(r, c):
                if dist[nr, nc] < 0:
                    dist[nr, nc] = dist[r, c] + 1
                    parent[(nr, nc)] = (r, c, dc, dr)
                    q.append((nr, nc))
        return dist, parent

    def solve(self):
        """Compute the path from home to exit (fills solution & moves)."""
        _, parent = self.bfs((0, self.home))
        path, moves = [], []
        cur = (self.rows - 1, self.entry)
        if cur != (0, self.home) and cur not in parent:
            self.solution, self.moves = [], []
            return
        while cur != (0, self.home):
            r, c, dc, dr = parent[cur]
            path.append(cur)
            moves.append((dc, dr))
            cur = (r, c)
        path.append(cur)
        self.solution = path[::-1]
        self.moves = moves[::-1]

    # ------------------------------------------------------------- statistics
    def dead_ends(self) -> int:
        dist, _ = self.bfs((0, self.home))
        count = 0
        for r in range(self.rows):
            for c in range(self.cols):
                if dist[r, c] >= 0 and sum(1 for _ in self.neighbours(r, c)) == 1:
                    count += 1
        return count

    def decoy_stats(self) -> tuple[float, int]:
        """Return (physical_open_pct, route_decoy_walls) for coupled mazes."""
        if not self.is_coupled():
            tot = self.h_open.size + self.v_open.size
            pct = 100.0 * float(self.h_open.sum() + self.v_open.sum()) / tot if tot else 0.0
            return pct, 0
        tot = self.h_phys.size + self.v_phys.size
        pct = 100.0 * float(self.h_phys.sum() + self.v_phys.sum()) / tot if tot else 0.0
        cols = self.cols
        offs = self.nub_offsets
        seen_edges: set[tuple[str, int, int]] = set()
        decoys = 0
        for (r, c) in self.solution:
            cands = [
                ("h", r, c),
                ("h", r, (c - 1) % cols),
            ]
            if r + 1 < self.rows:
                cands.append(("v", r, c))
            if r > 0:
                cands.append(("v", r - 1, c))
            for kind, er, ec in cands:
                key = (kind, er, ec)
                if key in seen_edges:
                    continue
                seen_edges.add(key)
                if kind == "h":
                    if not self.h_open[er, ec] and any(self.h_phys[er, (ec + o) % cols] for o in offs):
                        decoys += 1
                else:
                    if not self.v_open[er, ec] and any(self.v_phys[er, (ec + o) % cols] for o in offs):
                        decoys += 1
        return pct, decoys

    def turns(self) -> int:
        """Number of direction changes along the solution."""
        t = 0
        for a, b in zip(self.moves, self.moves[1:]):
            if a != b:
                t += 1
        return t

    # ----------------------------------------------------------- persistence
    def to_dict(self) -> dict:
        data = {
            "rows": self.rows,
            "cols": self.cols,
            "h_open": "".join("1" if x else "0" for x in self.h_open.ravel()),
            "v_open": "".join("1" if x else "0" for x in self.v_open.ravel()),
            "home": self.home,
            "entry": self.entry,
        }
        if self.h_phys is not None and self.v_phys is not None:
            data["h_phys"] = "".join("1" if x else "0" for x in self.h_phys.ravel())
            data["v_phys"] = "".join("1" if x else "0" for x in self.v_phys.ravel())
            data["nub_offsets"] = list(self.nub_offsets)
        return data

    @classmethod
    def from_dict(cls, d: dict) -> "Maze":
        rows, cols = int(d["rows"]), int(d["cols"])
        h = np.array([ch == "1" for ch in d["h_open"]], dtype=bool).reshape(rows, cols)
        v = np.array([ch == "1" for ch in d["v_open"]], dtype=bool)
        v = v.reshape(max(rows - 1, 0), cols)
        h_phys = v_phys = None
        nub_offsets = (0,)
        if "h_phys" in d and "v_phys" in d and "nub_offsets" in d:
            h_phys = np.array([ch == "1" for ch in d["h_phys"]], dtype=bool).reshape(rows, cols)
            v_phys = np.array([ch == "1" for ch in d["v_phys"]], dtype=bool)
            v_phys = v_phys.reshape(max(rows - 1, 0), cols)
            nub_offsets = tuple(int(o) for o in d["nub_offsets"])
        m = cls(rows, cols, h, v, int(d["home"]), int(d["entry"]),
                h_phys=h_phys, v_phys=v_phys, nub_offsets=nub_offsets)
        m.solve()
        return m


# ---------------------------------------------------------------------------
# generation
# ---------------------------------------------------------------------------

def _edges(rows: int, cols: int):
    """List of edges as (kind, r, c, cell_a, cell_b)."""
    edges = []
    if cols > 1:
        for r in range(rows):
            for c in range(cols):
                edges.append(("h", r, c, (r, c), (r, (c + 1) % cols)))
    for r in range(rows - 1):
        for c in range(cols):
            edges.append(("v", r, c, (r, c), (r + 1, c)))
    return edges


def _weighted_pick(rng: random.Random, items, weights):
    total = sum(weights)
    x = rng.random() * total
    acc = 0.0
    for item, w in zip(items, weights):
        acc += w
        if x < acc:
            return item
    return items[-1]


def generate(rows: int, cols: int, algorithm: str = "backtracker", seed: int = 1,
             horizontal_bias: float = 1.0, loops: float = 0.0,
             longest: bool = True) -> Maze:
    """Generate a perfect maze (plus optional loops) on a wrapped grid."""
    if rows < 1 or cols < 1:
        raise ValueError("maze needs at least one row and one column")
    rng = random.Random(seed)
    hb = max(0.05, float(horizontal_bias))
    edges = _edges(rows, cols)
    weight = {e[:3]: (hb if e[0] == "h" else 1.0) for e in edges}
    adj = {(r, c): [] for r in range(rows) for c in range(cols)}
    for e in edges:
        _, _, _, a, b = e
        adj[a].append((e, b))
        adj[b].append((e, a))

    open_edges = set()

    if algorithm == "prim":
        start = (int(rng.random() * rows), int(rng.random() * cols))
        visited = {start}
        frontier = list(adj[start])
        while frontier:
            item = _weighted_pick(rng, frontier, [weight[e[:3]] for e, _ in frontier])
            frontier.remove(item)
            e, n = item
            if n in visited:
                continue
            visited.add(n)
            open_edges.add(e[:3])
            frontier.extend((e2, n2) for e2, n2 in adj[n] if n2 not in visited)

    elif algorithm == "kruskal":
        parent = {cell: cell for cell in adj}

        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        # Efraimidis-Spirakis weighted random permutation
        keyed = sorted(edges, key=lambda e: -(rng.random() ** (1.0 / weight[e[:3]])))
        for e in keyed:
            ra, rb = find(e[3]), find(e[4])
            if ra != rb:
                parent[ra] = rb
                open_edges.add(e[:3])

    elif algorithm == "wilson":
        cells = list(adj)
        in_tree = {cells[int(rng.random() * len(cells))]}
        remaining = [c for c in cells if c not in in_tree]
        order = sorted(remaining, key=lambda _: rng.random())
        for start in order:
            if start in in_tree:
                continue
            # loop-erased random walk
            walk_next = {}
            cur = start
            while cur not in in_tree:
                opts = adj[cur]
                e, n = _weighted_pick(rng, opts, [weight[x[0][:3]] for x in opts])
                walk_next[cur] = (e, n)
                cur = n
            cur = start
            while cur not in in_tree:
                e, n = walk_next[cur]
                open_edges.add(e[:3])
                in_tree.add(cur)
                cur = n

    else:  # recursive backtracker (iterative DFS)
        start = (int(rng.random() * rows), int(rng.random() * cols))
        visited = {start}
        stack = [start]
        while stack:
            cur = stack[-1]
            opts = [(e, n) for e, n in adj[cur] if n not in visited]
            if not opts:
                stack.pop()
                continue
            e, n = _weighted_pick(rng, opts, [weight[x[0][:3]] for x in opts])
            visited.add(n)
            open_edges.add(e[:3])
            stack.append(n)

    # optional loops: knock out some extra walls
    if loops > 0:
        closed = [e[:3] for e in edges if e[:3] not in open_edges]
        n_extra = int(round(len(closed) * min(loops, 100.0) / 100.0))
        closed.sort(key=lambda _: rng.random())
        open_edges.update(closed[:n_extra])

    h_open = np.zeros((rows, cols), dtype=bool)
    v_open = np.zeros((max(rows - 1, 0), cols), dtype=bool)
    for kind, r, c in open_edges:
        if kind == "h":
            h_open[r, c] = True
        else:
            v_open[r, c] = True

    maze = Maze(rows, cols, h_open, v_open)
    _place_home_and_exit(maze, rng, longest)
    maze.solve()
    return maze


def aperiodic_offsets(cols: int, nubs: int) -> tuple[int, ...] | None:
    """Choose ``nubs`` maximally balanced, strictly aperiodic column offsets with ``o[0] = 0``.

    Returns ``None`` when ``cols < 2 * nubs + 1`` (too few columns to space
    the nubs at least 2 columns apart without rotational symmetry).
    """
    import math

    if nubs <= 1:
        return (0,)
    if cols < 2 * nubs + 1:
        return None

    def is_aperiodic(offs) -> bool:
        s = set(offs)
        return all({(x + k) % cols for x in s} != s for k in range(1, cols))

    def min_gap(offs) -> int:
        return min((offs[(k + 1) % nubs] - offs[k]) % cols for k in range(nubs))

    base = [int(round(j * cols / nubs)) % cols for j in range(nubs)]
    if len(set(base)) == nubs and is_aperiodic(base) and min_gap(base) >= 2:
        return tuple(sorted(base))

    cands = []
    for i in range(1, nubs):
        for d in (-1, 1, -2, 2):
            c = base.copy()
            c[i] = (c[i] + d) % cols
            if len(set(c)) == nubs and 0 in c:
                cands.append(sorted(c))
    for i in range(1, nubs):
        for j in range(i + 1, nubs):
            for d1 in (-1, 1):
                for d2 in (-1, 1):
                    c = base.copy()
                    c[i] = (c[i] + d1) % cols
                    c[j] = (c[j] + d2) % cols
                    if len(set(c)) == nubs and 0 in c:
                        cands.append(sorted(c))

    best = None
    best_cost = 1e18
    for c in cands:
        if not is_aperiodic(c):
            continue
        gaps = [(c[(k + 1) % nubs] - c[k]) % cols for k in range(nubs)]
        mg = min(gaps)
        if mg < 2:
            continue
        angles = [2.0 * math.pi * x / cols for x in c]
        cm = math.hypot(sum(math.cos(a) for a in angles), sum(math.sin(a) for a in angles))
        var = sum((g - cols / nubs) ** 2 for g in gaps)
        cost = -mg * 100.0 + var * 5.0 + cm * 2.0
        if cost < best_cost:
            best_cost = cost
            best = c

    if best is not None:
        return tuple(best)
    # Deterministic fallback: gaps 2, 2, ..., cols - 2*(nubs-1) >= 3, always aperiodic.
    return tuple(2 * j for j in range(nubs))


def _effective_from_phys(h_phys: np.ndarray, v_phys: np.ndarray,
                         offsets: tuple[int, ...]) -> tuple[np.ndarray, np.ndarray]:
    h_eff = np.ones_like(h_phys, dtype=bool)
    v_eff = np.ones_like(v_phys, dtype=bool)
    for o in offsets:
        h_eff &= np.roll(h_phys, -o, axis=1)
        if v_phys.shape[0] > 0:
            v_eff &= np.roll(v_phys, -o, axis=1)
    return h_eff, v_eff


def generate_coupled(rows: int, cols: int, offsets: tuple[int, ...],
                     algorithm: str = "backtracker", seed: int = 1,
                     horizontal_bias: float = 1.0, loops: float = 0.0,
                     longest: bool = True) -> Maze:
    """Generate a full-360° coupled maze for aperiodically spaced nubs.

    An effective passage at ``(r, c)`` is open iff every physical groove
    ``(r, (c + o) % cols)`` for ``o`` in ``offsets`` is open.  Remaining
    closed physical walls that open no new effective passage are carved as
    pure visual decoys.
    """
    if rows < 1 or cols < 1:
        raise ValueError("maze needs at least one row and one column")
    off_arr = tuple(int(o) % cols for o in offsets)
    if len(set(off_arr)) <= 1:
        return generate(rows, cols, algorithm, seed, horizontal_bias, loops, longest)

    rng = random.Random(seed)
    hb = max(0.05, float(horizontal_bias))

    edge_need = [0] * cols
    phys_dep = [[] for _ in range(cols)]
    for c in range(cols):
        m = 0
        for o in off_arr:
            k = (c + o) % cols
            m |= 1 << k
            phys_dep[k].append(c)
        edge_need[c] = m

    h_pmask = [0] * rows
    v_pmask = [0] * max(rows - 1, 0)
    h_emask = [0] * rows
    v_emask = [0] * max(rows - 1, 0)

    def newly_opened(pmask: int, emask: int, c: int) -> list[int]:
        need = edge_need[c]
        new_bits = need & ~pmask
        if not new_bits:
            return []
        np_mask = pmask | need
        seen = 0
        opened = []
        nb = new_bits
        while nb:
            lsb = nb & -nb
            k = lsb.bit_length() - 1
            nb ^= lsb
            for c2 in phys_dep[k]:
                bit = 1 << c2
                if not (emask & bit) and not (seen & bit):
                    seen |= bit
                    if (np_mask & edge_need[c2]) == edge_need[c2]:
                        opened.append(c2)
        return opened

    parent = list(range(rows * cols))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    def ec_ids(kind: str, r: int, c: int):
        if kind == "h":
            return r * cols + c, r * cols + (c + 1) % cols
        return r * cols + c, (r + 1) * cols + c

    def eval_carve(kind: str, r: int, c: int):
        pm = h_pmask[r] if kind == "h" else v_pmask[r]
        em = h_emask[r] if kind == "h" else v_emask[r]
        opened = newly_opened(pm, em, c)
        added_bits = (edge_need[c] & ~pm).bit_count()
        tmp: dict[int, int] = {}

        def tf(x: int) -> int:
            x = find(x)
            while x in tmp and tmp[x] != x:
                x = tmp[x]
            return x

        cyc = 0
        for c2 in opened:
            a, b = ec_ids(kind, r, c2)
            ra, rb = tf(a), tf(b)
            if ra == rb:
                cyc += 1
            else:
                tmp[ra] = rb
        return cyc, added_bits, opened

    def commit(kind: str, r: int, c: int, opened: list[int]):
        if kind == "h":
            h_pmask[r] |= edge_need[c]
            for c2 in opened:
                h_emask[r] |= 1 << c2
        else:
            v_pmask[r] |= edge_need[c]
            for c2 in opened:
                v_emask[r] |= 1 << c2
        for c2 in opened:
            a, b = ec_ids(kind, r, c2)
            union(a, b)

    edges = []
    if cols > 1:
        for r in range(rows):
            for c in range(cols):
                edges.append(("h", r, c, r * cols + c, r * cols + (c + 1) % cols))
    for r in range(rows - 1):
        for c in range(cols):
            edges.append(("v", r, c, r * cols + c, (r + 1) * cols + c))
    adj = [[] for _ in range(rows * cols)]
    for e in edges:
        adj[e[3]].append((e, e[4]))
        adj[e[4]].append((e, e[3]))

    if algorithm == "kruskal":
        keyed = sorted(edges, key=lambda e: -(rng.random() ** (1.0 / (hb if e[0] == "h" else 1.0))))
        for kind, r, c, a, b in keyed:
            if find(a) == find(b):
                continue
            cyc, _, opened = eval_carve(kind, r, c)
            if cyc == 0:
                commit(kind, r, c, opened)

    elif algorithm == "prim":
        start = int(rng.random() * (rows * cols))
        in_tree = {start}
        frontier = list(adj[start])
        while frontier:
            valid, ws = [], []
            for e, n in frontier:
                if find(n) == find(start):
                    continue
                cyc, _, opened = eval_carve(e[0], e[1], e[2])
                if cyc == 0:
                    valid.append((e, n, opened))
                    ws.append(hb if e[0] == "h" else 1.0)
            if not valid:
                break
            e, n, opened = _weighted_pick(rng, valid, ws)
            commit(e[0], e[1], e[2], opened)
            rs = find(start)
            new_cells = [u for u in range(rows * cols) if u not in in_tree and find(u) == rs]
            for u in new_cells:
                in_tree.add(u)
                frontier.extend((e2, n2) for e2, n2 in adj[u] if find(n2) != rs)
            frontier = [(e2, n2) for e2, n2 in frontier if find(n2) != rs]

    elif algorithm == "wilson":
        start = int(rng.random() * (rows * cols))
        order = [u for u in range(rows * cols) if u != start]
        order.sort(key=lambda _: rng.random())
        for seed_u in order:
            if find(seed_u) == find(start):
                continue
            walk_next = {}
            cur = seed_u
            steps_w = 0
            while find(cur) != find(start) and steps_w < 4 * rows * cols:
                opts = adj[cur]
                e, n = _weighted_pick(rng, opts, [hb if x[0][0] == "h" else 1.0 for x in opts])
                walk_next[cur] = (e, n)
                cur = n
                steps_w += 1
            if find(cur) != find(start):
                continue
            cur = seed_u
            while find(cur) != find(start) and cur in walk_next:
                e, n = walk_next[cur]
                if find(e[3]) != find(e[4]):
                    cyc, _, opened = eval_carve(e[0], e[1], e[2])
                    if cyc == 0:
                        commit(e[0], e[1], e[2], opened)
                cur = n

    else:  # recursive backtracker (iterative DFS, strictly cycle-free)
        start = int(rng.random() * (rows * cols))
        stack = [start]
        while stack:
            cur = stack[-1]
            opts, ws = [], []
            for e, n in adj[cur]:
                if find(n) == find(cur):
                    continue
                cyc, ab, opened = eval_carve(e[0], e[1], e[2])
                if cyc == 0:
                    opts.append((e, n, opened))
                    ws.append((hb if e[0] == "h" else 1.0) / (1.0 + 0.25 * ab))
            if not opts:
                stack.pop()
                continue
            e, n, opened = _weighted_pick(rng, opts, ws)
            commit(e[0], e[1], e[2], opened)
            stack.append(n)

    # Zero-cycle Kruskal sweep to attach any remaining compatible cells
    rem = [e for e in edges if find(e[3]) != find(e[4])]
    rem.sort(key=lambda e: -(rng.random() ** (1.0 / (hb if e[0] == "h" else 1.0))))
    for kind, r, c, a, b in rem:
        if find(a) == find(b):
            continue
        cyc, _, opened = eval_carve(kind, r, c)
        if cyc == 0:
            commit(kind, r, c, opened)

    def has_solution() -> bool:
        bot = {find(c) for c in range(cols)}
        top_r = (rows - 1) * cols
        return any(find(top_r + c) in bot for c in range(cols))

    # Minimal-cycle bridge pass only if row 0 cannot yet reach the top row
    if not has_solution():
        for max_cyc in (1, 2, 99):
            for kind, r, c, a, b in rem:
                if find(a) == find(b):
                    continue
                cyc, _, opened = eval_carve(kind, r, c)
                if cyc <= max_cyc:
                    commit(kind, r, c, opened)
                    if has_solution():
                        break
            if has_solution():
                break

    # Optional extra loops
    if loops > 0:
        closed = [(kind, r, c) for kind, r, c, _, _ in edges
                  if not ((h_emask[r] if kind == "h" else v_emask[r]) & (1 << c))]
        n_extra = int(round(len(closed) * min(loops, 100.0) / 100.0))
        closed.sort(key=lambda _: rng.random())
        for kind, r, c in closed[:n_extra]:
            pm = h_pmask[r] if kind == "h" else v_pmask[r]
            em = h_emask[r] if kind == "h" else v_emask[r]
            commit(kind, r, c, newly_opened(pm, em, c))

    # Materialize physical & effective arrays
    h_phys = np.array([[(m >> c) & 1 for c in range(cols)] for m in h_pmask], dtype=bool)
    v_phys = np.array([[(m >> c) & 1 for c in range(cols)] for m in v_pmask], dtype=bool)
    v_phys = v_phys.reshape(max(rows - 1, 0), cols)
    h_eff, v_eff = _effective_from_phys(h_phys, v_phys, off_arr)

    # Pure decoy camouflage: open closed physical walls that add zero effective passages
    phys_cands = (
        [("h", r, k) for r in range(rows) for k in range(cols) if not h_phys[r, k]]
        + [("v", r, k) for r in range(rows - 1) for k in range(cols) if not v_phys[r, k]]
    )
    phys_cands.sort(key=lambda _: rng.random())
    for kind, r, k in phys_cands:
        rp = h_phys[r] if kind == "h" else v_phys[r]
        re = h_eff[r] if kind == "h" else v_eff[r]
        opens_any = False
        for o in off_arr:
            c2 = (k - o) % cols
            if re[c2]:
                continue
            if all(rp[(c2 + o2) % cols] or ((c2 + o2) % cols == k) for o2 in off_arr):
                opens_any = True
                break
        if not opens_any:
            rp[k] = True

    he2, ve2 = _effective_from_phys(h_phys, v_phys, off_arr)
    assert np.array_equal(he2, h_eff) and np.array_equal(ve2, v_eff)

    maze = Maze(rows, cols, h_eff, v_eff, h_phys=h_phys, v_phys=v_phys, nub_offsets=off_arr)
    _place_home_and_exit(maze, rng, longest)
    maze.solve()
    return maze


def _place_home_and_exit(maze: Maze, rng: random.Random, longest: bool):
    top = maze.rows - 1
    if longest:
        best = None
        for home in range(maze.cols):
            dist, _ = maze.bfs((0, home))
            row = dist[top]
            for entry in range(maze.cols):
                d = int(row[entry])
                if d < 0:
                    continue
                key = (d, rng.random())
                if best is None or key > best[0]:
                    best = (key, home, entry)
        maze.home, maze.entry = best[1], best[2]
    else:
        pairs = []
        for home in range(maze.cols):
            dist, _ = maze.bfs((0, home))
            row = dist[top]
            for entry in range(maze.cols):
                if row[entry] >= 0:
                    pairs.append((home, entry))
        pairs.sort(key=lambda _: rng.random())
        maze.home, maze.entry = pairs[0]
