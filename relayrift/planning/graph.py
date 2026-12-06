"""Integer difference constraints with fact-tagged edges.

An edge ``(u, v, w, fact)`` means ``offset[v] - offset[u] <= w``; ``fact`` is
the evidence row that produced it, so every derived bound can be replayed.
A closed interval contributes two edges, missing bounds contribute none, and a
negative cycle means the evidence cannot hold together.
"""


def interval_edges(left, right, low, high, fact):
    edges = []
    if high is not None:
        edges.append((left, right, high, fact))
    if low is not None:
        edges.append((right, left, -low, fact))
    return edges


def closure(nodes, edges):
    index = {node: number for number, node in enumerate(nodes)}
    size = len(nodes)
    matrix = [[None] * size for _ in range(size)]
    for number in range(size):
        matrix[number][number] = 0
    for start, end, weight, _ in edges:
        if start not in index or end not in index:
            continue
        i, j = index[start], index[end]
        if matrix[i][j] is None or weight < matrix[i][j]:
            matrix[i][j] = weight
    for via in range(size):
        row_via = matrix[via]
        for i in range(size):
            prefix = matrix[i][via]
            if prefix is None:
                continue
            row = matrix[i]
            for j in range(size):
                tail = row_via[j]
                if tail is None:
                    continue
                candidate = prefix + tail
                if row[j] is None or candidate < row[j]:
                    row[j] = candidate
    for number in range(size):
        if matrix[number][number] is not None and matrix[number][number] < 0:
            return None
    return matrix


def shortest_path(nodes, edges, matrix, start, end):
    """One tight path start -> end, as fact-tagged edges (``None`` if unbounded)."""
    index = {node: number for number, node in enumerate(nodes)}
    if start not in index or end not in index:
        return None
    if start == end:
        return []
    outgoing = {}
    for edge in edges:
        outgoing.setdefault(edge[0], []).append(edge)
    for key in outgoing:
        outgoing[key].sort(key=lambda edge: (edge[2], edge[1], edge[3]))
    predecessor = {start: None}
    pending = [start]
    while pending:
        node = pending.pop(0)
        if node == end:
            break
        target = matrix[index[node]][index[end]]
        if target is None:
            continue
        for edge in outgoing.get(node, ()):
            tail = edge[1]
            if tail in predecessor:
                continue
            suffix = matrix[index[tail]][index[end]]
            if suffix is not None and edge[2] + suffix == target:
                predecessor[tail] = edge
                pending.append(tail)
    if end not in predecessor:
        return None
    trail, cursor = [], end
    while predecessor[cursor] is not None:
        edge = predecessor[cursor]
        trail.append({"from": edge[0], "to": edge[1], "upper": edge[2], "fact": edge[3]})
        cursor = edge[0]
    return list(reversed(trail))
