def negative_cycle(nodes, edges):
    """Return a directed contradiction, including one in an unanchored component."""
    best = dict.fromkeys(nodes, 0)
    predecessor = {}
    for _ in nodes:
        changed = None
        for edge in edges:
            candidate = best[edge.start] + edge.weight
            if candidate < best[edge.end]:
                best[edge.end] = candidate
                predecessor[edge.end] = edge
                changed = edge.end
        if changed is None:
            return []
    for _ in nodes:
        changed = predecessor[changed].start
    loop, cursor = [], changed
    while True:
        edge = predecessor[cursor]
        loop.append(edge)
        cursor = edge.start
        if cursor == changed:
            return list(reversed(loop))
