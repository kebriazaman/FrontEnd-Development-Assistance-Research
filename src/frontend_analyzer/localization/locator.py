from __future__ import annotations

from collections import defaultdict, deque
from pathlib import Path

from frontend_analyzer.analysis.project_index import ProjectIndex
from frontend_analyzer.models import AffectedEvidence, AffectedSnippet, SchemaChange


class AffectedCodeLocator:
    """Localize frontend symbols/fields connected to a changed runtime API endpoint."""

    def __init__(self, index: ProjectIndex):
        self.index = index

    def locate(self, method: str, endpoint: str, changes: list[SchemaChange]) -> tuple[list[AffectedEvidence], list[AffectedSnippet]]:
        endpoint_id = f"endpoint:{method}:{endpoint}"
        graph = self.index.graph
        if endpoint_id not in graph.nodes:
            # Runtime endpoint was not found statically. Return keyword fallback evidence.
            return self._keyword_fallback(changes)

        # From endpoint walk backwards through CALLS_ENDPOINT/CALLS to services, hooks and callers.
        upstream_paths = graph.bfs(
            [endpoint_id],
            direction="in",
            edge_kinds={"CALLS_ENDPOINT", "CALLS"},
            max_depth=8,
        )
        reachable_symbols = {node_id for node_id in upstream_paths if graph.nodes.get(node_id) and graph.nodes[node_id].kind in {"function", "hook", "component"}}

        # Once a parent component has been reached, include child components it renders. This models
        # common React data flow where API data is passed from a hook-owning parent into child props.
        queue = deque([(node_id, 0) for node_id in reachable_symbols if graph.nodes[node_id].kind == "component"])
        while queue:
            current, depth = queue.popleft()
            if depth >= 5:
                continue
            for edge in graph.outgoing(current, {"RENDERS_COMPONENT"}):
                if edge.target not in reachable_symbols:
                    reachable_symbols.add(edge.target)
                    parent_path = upstream_paths.get(current, [endpoint_id, current])
                    upstream_paths[edge.target] = parent_path + [edge.target]
                    queue.append((edge.target, depth + 1))

        old_paths = [c.old_path for c in changes if c.old_path]
        old_leafs = {self._leaf(path) for path in old_paths}
        evidence: list[AffectedEvidence] = []
        selected_symbols: dict[str, set[str]] = defaultdict(set)

        # Keep service/hook/component chain as context, but mark files with direct changed-field usage strongest.
        direct_match_symbols: set[str] = set()
        for symbol_id in reachable_symbols:
            for edge in graph.outgoing(symbol_id, {"READS_FIELD", "RENDERS_FIELD"}):
                field_node = graph.nodes.get(edge.target)
                if not field_node:
                    continue
                field_path = str(field_node.metadata.get("path", ""))
                leaf = str(field_node.metadata.get("leaf", ""))
                if self._matches_changed_field(field_path, leaf, old_paths, old_leafs):
                    direct_match_symbols.add(symbol_id)
                    path_names = [graph.nodes[n].name for n in upstream_paths.get(symbol_id, [endpoint_id, symbol_id]) if n in graph.nodes]
                    evidence.append(
                        AffectedEvidence(
                            file=field_node.file or graph.nodes[symbol_id].file or "",
                            symbol=graph.nodes[symbol_id].name,
                            line=field_node.line,
                            reason="Rendered/used field matches the removed or changed API field.",
                            field_expression=field_node.name,
                            dependency_path=path_names,
                        )
                    )
                    selected_symbols[graph.nodes[symbol_id].file or ""].add(graph.nodes[symbol_id].name)

        # Include chain symbols needed by LLM for context from endpoint to each direct match.
        for matched in direct_match_symbols:
            for node_id in upstream_paths.get(matched, []):
                node = graph.nodes.get(node_id)
                if node and node.kind in {"function", "hook", "component"} and node.file:
                    selected_symbols[node.file].add(node.name)
                    if node_id != matched:
                        evidence.append(
                            AffectedEvidence(
                                file=node.file,
                                symbol=node.name,
                                line=node.line,
                                reason="Dependency-chain context for the affected UI field.",
                                dependency_path=[graph.nodes[n].name for n in upstream_paths.get(matched, []) if n in graph.nodes],
                            )
                        )

        # If endpoint maps statically but no exact field exists (e.g., mapping helper), include reachable chain
        # plus keyword fallback; this avoids silently returning an empty package.
        if not direct_match_symbols:
            fallback_evidence, fallback_snippets = self._keyword_fallback(changes, reachable_symbols)
            return fallback_evidence, fallback_snippets

        snippets = self._snippets(selected_symbols, evidence)
        return self._dedupe_evidence(evidence), snippets

    @staticmethod
    def _leaf(path: str) -> str:
        return path.replace("[]", "").split(".")[-1]

    def _matches_changed_field(self, field_path: str, leaf: str, old_paths: list[str], old_leafs: set[str]) -> bool:
        normalized = field_path.replace("[]", "")
        if leaf in old_leafs:
            return True
        for old in old_paths:
            old_normalized = old.replace("[]", "")
            if normalized.endswith(old_normalized) or old_normalized.endswith(normalized):
                return True
        return False

    def _keyword_fallback(self, changes: list[SchemaChange], reachable_symbols: set[str] | None = None) -> tuple[list[AffectedEvidence], list[AffectedSnippet]]:
        old_leafs = {self._leaf(c.old_path) for c in changes if c.old_path}
        evidence: list[AffectedEvidence] = []
        selected: dict[str, set[str]] = defaultdict(set)
        allowed = reachable_symbols or set()
        for analysis in self.index.files.values():
            for field in analysis.field_uses:
                if field.leaf not in old_leafs:
                    continue
                symbol = self.index.symbol_by_file_name.get((analysis.file, field.enclosing_symbol or ""))
                if allowed and symbol and symbol.id not in allowed:
                    continue
                evidence.append(
                    AffectedEvidence(
                        file=analysis.file,
                        symbol=field.enclosing_symbol,
                        line=field.line,
                        reason="Keyword/field fallback: changed API field name occurs in a JavaScript property access.",
                        field_expression=field.expression,
                    )
                )
                if field.enclosing_symbol:
                    selected[analysis.file].add(field.enclosing_symbol)
        return self._dedupe_evidence(evidence), self._snippets(selected, evidence)

    def _snippets(self, selected: dict[str, set[str]], evidence: list[AffectedEvidence]) -> list[AffectedSnippet]:
        reasons_by_symbol: dict[tuple[str, str], set[str]] = defaultdict(set)
        for item in evidence:
            if item.symbol:
                reasons_by_symbol[(item.file, item.symbol)].add(item.reason)
        output: list[AffectedSnippet] = []
        for file_name, names in selected.items():
            analysis = self.index.files.get(file_name)
            if not analysis:
                continue
            for symbol in analysis.symbols:
                if symbol.name not in names:
                    continue
                output.append(
                    AffectedSnippet(
                        file=str(Path(symbol.file).relative_to(self.index.config.project_path)),
                        symbol=symbol.name,
                        kind=symbol.kind,
                        start_line=symbol.start_line,
                        end_line=symbol.end_line,
                        source=symbol.source,
                        reasons=sorted(reasons_by_symbol.get((symbol.file, symbol.name), {"Dependency context"})),
                    )
                )
        return sorted(output, key=lambda s: (s.file, s.start_line))

    @staticmethod
    def _dedupe_evidence(items: list[AffectedEvidence]) -> list[AffectedEvidence]:
        seen = set()
        output = []
        for item in items:
            key = (item.file, item.symbol, item.line, item.reason, item.field_expression)
            if key in seen:
                continue
            seen.add(key)
            output.append(item)
        return output
