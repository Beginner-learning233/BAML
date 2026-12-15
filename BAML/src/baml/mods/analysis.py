"""Static comparison of verified file maps. Never interpret a filename as a path."""
from collections import defaultdict
from dataclasses import dataclass


@dataclass(frozen=True)
class Finding:
    kind: str
    packages: tuple[str, ...]
    path: str = ""


@dataclass(frozen=True)
class Analysis:
    collisions: list[Finding]
    problems: list[Finding]
    conflicting: set[str]
    affected: set[str]


def cycles(graph):
    """Iterative Kosaraju traversal. Each cyclic component is reported once."""
    reverse = {node: [] for node in graph}
    for node, adjacent in graph.items():
        for target in adjacent:
            reverse[target].append(node)
    seen, finished = set(), []
    for root in graph:
        if root in seen:
            continue
        stack = [(root, False)]
        while stack:
            node, closing = stack.pop()
            if closing:
                finished.append(node)
            elif node not in seen:
                seen.add(node)
                stack.append((node, True))
                stack.extend((target, False) for target in graph[node] if target not in seen)
    seen.clear()
    for root in reversed(finished):
        if root in seen:
            continue
        members, stack = [], [root]
        while stack:
            node = stack.pop()
            if node not in seen:
                members.append(node)
                seen.add(node)
                stack.extend(reverse[node])
        if len(members) > 1 or root in graph[root]:
            yield members


def analyze(records, enabled, declarations, invalid):
    positions = {m.id: i for i, m in enumerate(records)}
    owners = defaultdict(dict)
    graph = {}
    problems, affected = [], set()
    for mod in records:
        if mod.id not in enabled:
            continue
        for relative, digest in mod.hashes.items():
            owners[relative.casefold()][mod.id] = digest
        graph[mod.id] = []
        for target in declarations.get(mod.id, ()):
            if target not in positions:
                kind = "depMissing"
            elif target in invalid:
                kind = "depInvalid"
            elif target not in enabled:
                kind = "depOff"
            else:
                graph[mod.id].append(target)
                if positions[target] <= positions[mod.id]:
                    continue
                kind = "depLate"
            problems.append(Finding(kind, (mod.id, target)))
            affected.add(mod.id)
    for members in cycles(graph):
        problems.append(Finding("depCycle", tuple(sorted(members, key=positions.get))))
        affected.update(members)
    collisions, conflicting = [], set()
    for path, mapping in owners.items():
        if len(mapping) > 1:
            kind = "sameFiles" if len(set(mapping.values())) == 1 else "diffFiles"
            collisions.append(Finding(kind, tuple(mapping), path))
            conflicting.update(mapping)
    collisions.sort(key=lambda issue: issue.path)
    return Analysis(collisions, problems, conflicting, affected)
