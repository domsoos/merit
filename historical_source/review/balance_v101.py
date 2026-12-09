"""Read-only allocation feasibility; no saved assignment plans or DB writes."""
from collections import deque

# Midnight after December 1 in America/New_York.
REVIEW_DEADLINE = 1796187600

def _maximum_flow(capacities, demands, seen):
    users = [u for u, capacity in capacities.items() if capacity > 0]
    items = [i for i, demand in demands.items() if demand > 0]
    target = sum(demands[i] for i in items)
    if target == 0:
        return 0
    if sum(capacities[u] for u in users) < target:
        return -1
    source = 0
    user_nodes = {u: n+1 for n, u in enumerate(users)}
    item_nodes = {i: n+1+len(users) for n, i in enumerate(items)}
    sink = len(users)+len(items)+1
    graph = [[] for _ in range(sink+1)]

    def edge(start, end, capacity):
        graph[start].append([end, capacity, len(graph[end])])
        graph[end].append([start, 0, len(graph[start])-1])

    for user in users:
        edge(source, user_nodes[user], capacities[user])
        for item in items:
            if (user, item) not in seen:
                edge(user_nodes[user], item_nodes[item], 1)
    for item in items:
        edge(item_nodes[item], sink, demands[item])

    flow = 0
    while flow < target:
        parents = [None]*len(graph)
        parents[source] = (-1, -1)
        queue = deque([source])
        while queue and parents[sink] is None:
            node = queue.popleft()
            for index, (end, capacity, _) in enumerate(graph[node]):
                if capacity > 0 and parents[end] is None:
                    parents[end] = (node, index)
                    queue.append(end)
                    if end == sink:
                        break
        if parents[sink] is None:
            break
        amount, node = target-flow, sink
        while node != source:
            start, index = parents[node]
            amount = min(amount, graph[start][index][1])
            node = start
        node = sink
        while node != source:
            start, index = parents[node]
            destination, _, reverse = graph[start][index]
            graph[start][index][1] -= amount
            graph[destination][reverse][1] += amount
            node = start
        flow += amount
    return flow

def admissible_items(db, user, candidates):
    candidates = set(candidates)
    if not candidates:
        return candidates

    # Dynamic roster: includes every approved reviewer, with no five-person cap.
    capacities = {
        u: 10 for (u,) in db.execute(
            'SELECT id FROM reviewers WHERE approved=1'
        )
    }
    demands = {item: 2 for (item,) in db.execute('SELECT id FROM items')}
    seen = set()
    for reviewer, item in db.execute(
        "SELECT reviewer,item FROM claims WHERE state IN ('active','submitted')"
    ):
        if item in demands:
            demands[item] -= 1
        if reviewer in capacities:
            capacities[reviewer] -= 1
        seen.add((reviewer, item))

    target = sum(max(0, demand) for demand in demands.values())
    if _maximum_flow(capacities, demands, seen) != target:
        return candidates

    allowed = set()
    for item in candidates:
        if demands.get(item, 0) <= 0 or capacities.get(user, 0) <= 0 or (user, item) in seen:
            continue
        remaining_capacities = dict(capacities)
        remaining_demands = dict(demands)
        remaining_capacities[user] -= 1
        remaining_demands[item] -= 1
        if _maximum_flow(
            remaining_capacities, remaining_demands,
            seen | {(user, item)}
        ) == target-1:
            allowed.add(item)
    return allowed
