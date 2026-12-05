from collections import deque


class Closure:
    def __init__(self, nodes, edges):
        self.ids = {node: i for i, node in enumerate(nodes)}
        self.outgoing = {node: [] for node in nodes}
        count = len(nodes)
        self.distances = distances = [[None] * count for _ in nodes]
        for i in range(count):
            distances[i][i] = 0
        for edge in edges:
            if edge.weight is None:
                continue
            self.outgoing[edge.start].append(edge)
            i, j = self.ids[edge.start], self.ids[edge.end]
            if distances[i][j] is None or edge.weight < distances[i][j]:
                distances[i][j] = edge.weight
        for k in range(count):
            via = distances[k]
            reachable = [(j, part) for j, part in enumerate(via) if part is not None]
            for row in distances:
                prefix = row[k]
                if prefix is None:
                    continue
                for j, part in reachable:
                    candidate = prefix + part
                    if row[j] is None or candidate < row[j]:
                        row[j] = candidate

    def upper(self, left, right):
        return self.distances[self.ids[left]][self.ids[right]]

    def path(self, left, right):
        if self.upper(left, right) is None:
            return []
        pending = deque([left])
        predecessor = {left: None}
        while pending:
            node = pending.popleft()
            if node == right:
                break
            remaining = self.upper(node, right)
            for edge in self.outgoing[node]:
                suffix = self.upper(edge.end, right)
                if edge.end not in predecessor and suffix is not None and edge.weight + suffix == remaining:
                    predecessor[edge.end] = edge
                    pending.append(edge.end)
        trail, node = [], right
        while predecessor[node] is not None:
            edge = predecessor[node]
            trail.append(edge.record())
            node = edge.start
        return list(reversed(trail))
