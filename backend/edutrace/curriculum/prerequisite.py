"""先修关系与图算法工具（不依赖具体学科）。"""
from __future__ import annotations

from collections import deque
from typing import Callable, Dict, Iterable, List, Optional, Set, Tuple


def transitive_closure(seeds: Iterable[int], prereq_map: Dict[int, List[int]]) -> Set[int]:
    """返回包含 seeds 及其所有（递归）先修单元的集合。"""
    result: Set[int] = set()
    queue = deque(seeds)
    while queue:
        cur = queue.popleft()
        if cur in result:
            continue
        result.add(cur)
        for pre in prereq_map.get(cur, []):
            if pre not in result:
                queue.append(pre)
    return result


def topological_order(
    unit_ids: Iterable[int],
    prereq_map: Dict[int, List[int]],
    priority: Optional[Callable[[int], tuple]] = None,
) -> Tuple[List[int], List[Tuple[int, int]]]:
    """Kahn 拓扑排序。

    返回 (排序后的 unit_id 列表, 被打破的环路边列表[(依赖方, 被依赖方)])。
    对检测到的环，按最弱约束（或任意）移除一条边并记录，保证硬性先修子图无环。
    """
    nodes = list(dict.fromkeys(unit_ids))
    node_set = set(nodes)
    # 只保留内部先修关系
    prereqs: Dict[int, Set[int]] = {u: set(p for p in prereq_map.get(u, []) if p in node_set and p != u) for u in nodes}
    broken: List[Tuple[int, int]] = []
    order: List[int] = []
    remaining = set(nodes)

    def available() -> List[int]:
        return [u for u in remaining if not (prereqs[u] & remaining)]

    while remaining:
        avail = available()
        if not avail:
            # 存在环：找一个剩余节点，移除它的一条来自剩余节点的先修边
            cur = sorted(remaining)[0]
            incoming = sorted(prereqs[cur] & remaining)
            if not incoming:
                # 理论上不会发生；防御性移除
                remaining.remove(cur)
                order.append(cur)
                continue
            victim = incoming[0]
            prereqs[cur].discard(victim)
            broken.append((cur, victim))
            continue
        if priority is not None:
            avail.sort(key=priority)
        chosen = avail[0]
        remaining.remove(chosen)
        order.append(chosen)
    return order, broken


def reverse_dependency_map(prereq_map: Dict[int, List[int]]) -> Dict[int, List[int]]:
    rev: Dict[int, List[int]] = {}
    for node, pres in prereq_map.items():
        for p in pres:
            rev.setdefault(p, []).append(node)
    return rev


def downstream_closure(node: int, dependents_map: Dict[int, List[int]]) -> Set[int]:
    result: Set[int] = set()
    queue = deque(dependents_map.get(node, []))
    while queue:
        cur = queue.popleft()
        if cur in result:
            continue
        result.add(cur)
        queue.extend(dependents_map.get(cur, []))
    return result
