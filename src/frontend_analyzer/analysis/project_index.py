from __future__ import annotations

from collections import defaultdict
from pathlib import Path

from frontend_analyzer.analysis.file_analyzer import JavaScriptFileAnalyzer
from frontend_analyzer.analysis.scanner import scan_source_files
from frontend_analyzer.config import AnalyzerConfig
from frontend_analyzer.graph.core import DependencyGraph, GraphEdge, GraphNode
from frontend_analyzer.models import FileAnalysis, FunctionSymbol


class ProjectIndex:
    def __init__(self, config: AnalyzerConfig):
        self.config = config
        self.file_analyzer = JavaScriptFileAnalyzer(config)
        self.files: dict[str, FileAnalysis] = {}
        self.graph = DependencyGraph()
        self.symbol_by_name: dict[str, list[FunctionSymbol]] = defaultdict(list)
        self.symbol_by_file_name: dict[tuple[str, str], FunctionSymbol] = {}
        self._mtime_ns: dict[str, int] = {}

    def build(self) -> None:
        self.files.clear()
        self._mtime_ns.clear()
        for path in scan_source_files(self.config):
            analysis = self.file_analyzer.analyze(path)
            self.files[analysis.file] = analysis
            self._mtime_ns[analysis.file] = path.stat().st_mtime_ns
        self._rebuild_graph()

    def refresh_if_changed(self) -> bool:
        current_paths = {str(path.resolve()): path for path in scan_source_files(self.config)}
        changed = False
        if set(current_paths) != set(self.files):
            changed = True
        else:
            for file_name, path in current_paths.items():
                if path.stat().st_mtime_ns != self._mtime_ns.get(file_name):
                    changed = True
                    break
        if changed:
            self.build()
        return changed

    def _rebuild_graph(self) -> None:
        self.graph = DependencyGraph()
        self.symbol_by_name = defaultdict(list)
        self.symbol_by_file_name = {}

        for analysis in self.files.values():
            for symbol in analysis.symbols:
                self.symbol_by_name[symbol.name].append(symbol)
                self.symbol_by_file_name[(symbol.file, symbol.name)] = symbol
                self.graph.add_node(GraphNode(symbol.id, symbol.kind, symbol.name, symbol.file, symbol.start_line))

        # API nodes + service->endpoint edges.
        for analysis in self.files.values():
            for api_call in analysis.api_calls:
                endpoint_id = f"endpoint:{api_call.method}:{api_call.endpoint}"
                self.graph.add_node(GraphNode(endpoint_id, "endpoint", f"{api_call.method} {api_call.endpoint}", metadata={"method": api_call.method, "endpoint": api_call.endpoint}))
                symbol = self.symbol_by_file_name.get((api_call.file, api_call.enclosing_symbol or ""))
                if symbol:
                    self.graph.add_edge(GraphEdge(symbol.id, endpoint_id, "CALLS_ENDPOINT", {"line": api_call.line}))

        # Resolve imports first so imported calls point to the correct file when possible.
        imports_by_file: dict[str, dict[str, FunctionSymbol]] = defaultdict(dict)
        for analysis in self.files.values():
            for binding in analysis.imports:
                target_file = self._resolve_import(analysis.file, binding.source_module)
                if target_file:
                    target = self.symbol_by_file_name.get((target_file, binding.imported_name))
                    if binding.imported_name == "default":
                        candidates = [s for (f, _), s in self.symbol_by_file_name.items() if f == target_file]
                        target = next((s for s in candidates if s.kind in {"component", "function", "hook"}), None)
                    if target:
                        imports_by_file[analysis.file][binding.local_name] = target

        for analysis in self.files.values():
            for call in analysis.function_calls:
                caller = self.symbol_by_file_name.get((analysis.file, call.enclosing_symbol or ""))
                if not caller:
                    continue
                callee = self.symbol_by_file_name.get((analysis.file, call.callee))
                if not callee:
                    callee = imports_by_file[analysis.file].get(call.callee)
                if not callee and len(self.symbol_by_name.get(call.callee, [])) == 1:
                    callee = self.symbol_by_name[call.callee][0]
                if callee:
                    self.graph.add_edge(GraphEdge(caller.id, callee.id, "CALLS", {"line": call.line}))

            for rendered in analysis.rendered_components:
                parent = self.symbol_by_file_name.get((analysis.file, rendered.enclosing_symbol or ""))
                child = self.symbol_by_file_name.get((analysis.file, rendered.component_name))
                if not child:
                    child = imports_by_file[analysis.file].get(rendered.component_name)
                if not child and len(self.symbol_by_name.get(rendered.component_name, [])) == 1:
                    child = self.symbol_by_name[rendered.component_name][0]
                if parent and child:
                    self.graph.add_edge(GraphEdge(parent.id, child.id, "RENDERS_COMPONENT", {"line": rendered.line}))

            # Explicit component-prop evidence. This supplements RENDERS_COMPONENT and helps
            # explain how API-derived values flow from a hook-owning parent into a child UI.
            for prop_pass in analysis.prop_passes:
                parent = self.symbol_by_file_name.get((analysis.file, prop_pass.enclosing_symbol or ""))
                child = self.symbol_by_file_name.get((analysis.file, prop_pass.component_name))
                if not child:
                    child = imports_by_file[analysis.file].get(prop_pass.component_name)
                if not child and len(self.symbol_by_name.get(prop_pass.component_name, [])) == 1:
                    child = self.symbol_by_name[prop_pass.component_name][0]
                if parent and child:
                    prop_id = f"prop:{child.id}:{prop_pass.prop_name}"
                    self.graph.add_node(GraphNode(prop_id, "prop", f"{child.name}.{prop_pass.prop_name}", child.file, child.start_line, {"prop_name": prop_pass.prop_name}))
                    self.graph.add_edge(GraphEdge(parent.id, prop_id, "PASSES_PROP", {"line": prop_pass.line, "expression": prop_pass.expression}))
                    self.graph.add_edge(GraphEdge(prop_id, child.id, "RECEIVED_BY"))

            for binding in analysis.prop_bindings:
                child = self.symbol_by_file_name.get((analysis.file, binding.component_name))
                if child:
                    prop_id = f"prop:{child.id}:{binding.prop_name}"
                    self.graph.add_node(GraphNode(prop_id, "prop", f"{child.name}.{binding.prop_name}", child.file, binding.line, {"prop_name": binding.prop_name}))
                    self.graph.add_edge(GraphEdge(child.id, prop_id, "RECEIVES_PROP"))

            for field in analysis.field_uses:
                owner = self.symbol_by_file_name.get((analysis.file, field.enclosing_symbol or ""))
                if not owner:
                    continue
                field_id = f"field:{analysis.file}:{field.line}:{field.expression}"
                kind = "jsx_binding" if field.in_jsx else "field_use"
                self.graph.add_node(
                    GraphNode(
                        field_id,
                        kind,
                        field.expression,
                        analysis.file,
                        field.line,
                        {"root": field.root, "path": field.path, "leaf": field.leaf, "in_jsx": field.in_jsx, "jsx_element": field.jsx_element},
                    )
                )
                self.graph.add_edge(GraphEdge(owner.id, field_id, "RENDERS_FIELD" if field.in_jsx else "READS_FIELD"))

            for state in analysis.states:
                owner = self.symbol_by_file_name.get((analysis.file, state.enclosing_symbol or ""))
                if owner:
                    state_id = f"state:{analysis.file}:{state.state_name}:{state.line}"
                    self.graph.add_node(GraphNode(state_id, "state", state.state_name, analysis.file, state.line, {"setter": state.setter_name}))
                    self.graph.add_edge(GraphEdge(owner.id, state_id, "DECLARES_STATE"))

    def _resolve_import(self, source_file: str, module: str) -> str | None:
        if not module.startswith("."):
            return None
        base = (Path(source_file).parent / module).resolve()
        candidates = [base]
        if base.suffix == "":
            for ext in self.config.source_extensions:
                candidates.append(Path(str(base) + ext))
            for ext in self.config.source_extensions:
                candidates.append(base / f"index{ext}")
        for candidate in candidates:
            candidate_str = str(candidate.resolve())
            if candidate_str in self.files:
                return candidate_str
        return None

    def summary(self) -> dict[str, int]:
        return {
            "files": len(self.files),
            "symbols": sum(len(a.symbols) for a in self.files.values()),
            "api_calls": sum(len(a.api_calls) for a in self.files.values()),
            "field_uses": sum(len(a.field_uses) for a in self.files.values()),
            "prop_passes": sum(len(a.prop_passes) for a in self.files.values()),
            "graph_nodes": len(self.graph.nodes),
            "graph_edges": len(self.graph.edges),
        }
