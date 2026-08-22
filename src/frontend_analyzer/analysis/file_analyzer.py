from __future__ import annotations

import re
from pathlib import Path

from frontend_analyzer.analysis.ast_utils import (
    enclosing_function,
    function_name,
    is_jsx_context,
    line_of,
    member_chain,
    text_of,
    walk,
)
from frontend_analyzer.analysis.js_parser import JavaScriptParser
from frontend_analyzer.config import AnalyzerConfig
from frontend_analyzer.models import (
    ApiCall,
    FieldUse,
    FileAnalysis,
    FunctionCall,
    FunctionSymbol,
    ImportBinding,
    RenderedComponent,
    StateBinding,
    PropPass,
    PropBinding,
)
from frontend_analyzer.util.url import canonicalize_static_endpoint

_HTTP_METHODS = {"get", "post", "put", "patch", "delete", "head", "options"}


class JavaScriptFileAnalyzer:
    def __init__(self, config: AnalyzerConfig):
        self.config = config
        self.parser = JavaScriptParser()

    def analyze(self, path: Path) -> FileAnalysis:
        source = path.read_bytes()
        tree = self.parser.parse(source)
        file_name = str(path.resolve())
        result = FileAnalysis(file=file_name)

        symbol_nodes: dict[str, object] = {}
        for node in walk(tree.root_node):
            if node.type in {"function_declaration", "arrow_function", "function_expression", "method_definition"}:
                name = function_name(node, source)
                if name:
                    kind = "component" if name[:1].isupper() else "hook" if name.startswith("use") else "function"
                    symbol_id = f"symbol:{file_name}:{name}:{line_of(node)}"
                    result.symbols.append(
                        FunctionSymbol(
                            id=symbol_id,
                            name=name,
                            file=file_name,
                            start_line=line_of(node),
                            end_line=int(node.end_point.row) + 1,
                            kind=kind,
                            source=text_of(node, source),
                        )
                    )
                    symbol_nodes[name] = node

        # Component parameter destructuring provides explicit prop-receive evidence in JavaScript/JSX.
        for symbol in result.symbols:
            if symbol.kind != "component":
                continue
            for prop_name in self._extract_component_props(symbol.source):
                result.prop_bindings.append(PropBinding(file_name, symbol.start_line, symbol.name, prop_name))

        for node in walk(tree.root_node):
            if node.type == "import_statement":
                result.imports.extend(self._extract_imports(node, source))
            elif node.type == "call_expression":
                api_call = self._extract_api_call(node, source, file_name)
                if api_call:
                    result.api_calls.append(api_call)
                function_call = self._extract_function_call(node, source, file_name)
                if function_call:
                    result.function_calls.append(function_call)
            elif node.type == "variable_declarator":
                state = self._extract_state(node, source, file_name)
                if state:
                    result.states.append(state)
            elif node.type == "member_expression":
                field_use = self._extract_field_use(node, source, file_name)
                if field_use:
                    result.field_uses.append(field_use)
            elif node.type in {"jsx_element", "jsx_self_closing_element"}:
                rendered = self._extract_rendered_component(node, source, file_name)
                if rendered:
                    result.rendered_components.append(rendered)
                    result.prop_passes.extend(self._extract_prop_passes(node, source, file_name, rendered))

        return result

    def _extract_imports(self, node, source: bytes) -> list[ImportBinding]:
        text = text_of(node, source)
        match = re.search(r"from\s+['\"]([^'\"]+)['\"]", text)
        if not match:
            # side-effect import or rare syntax is not useful for symbol resolution.
            return []
        module = match.group(1)
        bindings: list[ImportBinding] = []
        clause = text[: match.start()].replace("import", "", 1).strip()
        if clause.startswith("{") and "}" in clause:
            body = clause[1 : clause.index("}")]
            for part in body.split(","):
                part = part.strip()
                if not part:
                    continue
                pieces = re.split(r"\s+as\s+", part)
                imported = pieces[0].strip()
                local = pieces[-1].strip()
                bindings.append(ImportBinding(local, imported, module, line_of(node)))
        elif clause.startswith("*"):
            match_ns = re.search(r"\*\s+as\s+(\w+)", clause)
            if match_ns:
                bindings.append(ImportBinding(match_ns.group(1), "*", module, line_of(node)))
        elif clause:
            default_name = clause.split(",", 1)[0].strip()
            if default_name:
                bindings.append(ImportBinding(default_name, "default", module, line_of(node)))
            if "{" in clause and "}" in clause:
                body = clause[clause.index("{") + 1 : clause.index("}")]
                for part in body.split(","):
                    part = part.strip()
                    if not part:
                        continue
                    pieces = re.split(r"\s+as\s+", part)
                    bindings.append(ImportBinding(pieces[-1].strip(), pieces[0].strip(), module, line_of(node)))
        return bindings

    def _callee_text(self, call_node, source: bytes) -> str:
        callee = call_node.child_by_field_name("function")
        if callee is None and call_node.named_children:
            callee = call_node.named_children[0]
        return text_of(callee, source) if callee else ""

    def _argument_nodes(self, call_node):
        arguments = call_node.child_by_field_name("arguments")
        if not arguments:
            return []
        return list(arguments.named_children)

    def _extract_stringish(self, node, source: bytes) -> str | None:
        if node.type in {"string", "template_string"}:
            return text_of(node, source)
        return None

    def _extract_api_call(self, node, source: bytes, file_name: str) -> ApiCall | None:
        callee = self._callee_text(node, source).replace("?.", ".")
        args = self._argument_nodes(node)
        if not args:
            return None

        method = None
        raw_url = None
        if callee == "fetch":
            method = "GET"
            raw_url = self._extract_stringish(args[0], source)
            if len(args) > 1:
                options_text = text_of(args[1], source)
                match = re.search(r"\bmethod\s*:\s*['\"]([A-Za-z]+)['\"]", options_text)
                if match:
                    method = match.group(1).upper()
        elif "." in callee:
            obj, candidate = callee.rsplit(".", 1)
            if candidate.lower() in _HTTP_METHODS and obj.split(".")[-1] in set(self.config.http_client_names):
                method = candidate.upper()
                raw_url = self._extract_stringish(args[0], source)

        if method is None or raw_url is None:
            return None
        endpoint = canonicalize_static_endpoint(raw_url)
        _fn_node, enclosing = enclosing_function(node, source)
        return ApiCall(
            file=file_name,
            line=line_of(node),
            enclosing_symbol=enclosing,
            method=method,
            endpoint=endpoint,
            raw_url=raw_url,
            callee=callee,
        )

    def _extract_function_call(self, node, source: bytes, file_name: str) -> FunctionCall | None:
        callee = self._callee_text(node, source).replace("?.", ".")
        if not callee:
            return None
        if callee == "fetch":
            return None
        if "." in callee and callee.rsplit(".", 1)[-1].lower() in _HTTP_METHODS:
            return None
        # For member calls (obj.fn), preserve final symbol name; imported/local calls are most useful.
        callee_name = callee.rsplit(".", 1)[-1]
        if not re.match(r"^[A-Za-z_$][\w$]*$", callee_name):
            return None
        _fn_node, enclosing = enclosing_function(node, source)
        if enclosing == callee_name:
            return None
        return FunctionCall(file_name, line_of(node), enclosing, callee_name)

    def _extract_state(self, node, source: bytes, file_name: str) -> StateBinding | None:
        name_node = node.child_by_field_name("name")
        value_node = node.child_by_field_name("value")
        if not name_node or not value_node or name_node.type != "array_pattern":
            return None
        names = [text_of(child, source) for child in name_node.named_children if child.type == "identifier"]
        if len(names) < 2:
            return None
        value_text = text_of(value_node, source)
        if not re.match(r"\s*useState\s*\(", value_text):
            return None
        _fn_node, enclosing = enclosing_function(node, source)
        return StateBinding(file_name, line_of(node), enclosing, names[0], names[1])

    def _extract_field_use(self, node, source: bytes, file_name: str) -> FieldUse | None:
        # Ignore nested member nodes that are just prefixes of a larger member expression.
        parent = node.parent
        if parent is not None and parent.type == "member_expression":
            parent_object = parent.child_by_field_name("object")
            if parent_object is not None and parent_object.start_byte == node.start_byte and parent_object.end_byte == node.end_byte:
                return None
        chain = member_chain(node, source)
        if not chain or "." not in chain:
            return None
        clean = chain.replace("?", "")
        pieces = [part for part in clean.split(".") if part]
        if len(pieces) < 2:
            return None
        root = pieces[0]
        path = ".".join(pieces[1:])
        leaf = pieces[-1]
        _fn_node, enclosing = enclosing_function(node, source)
        in_jsx, element = is_jsx_context(node)
        return FieldUse(file_name, line_of(node), enclosing, chain, root, path, leaf, in_jsx, element)

    def _extract_component_props(self, source_text: str) -> list[str]:
        # Controlled React patterns: function Comp({ a, b }) and const Comp = ({ a, b }) => ...
        match = re.search(r"(?:function\s+[A-Za-z_$][\w$]*\s*\(|=\s*\()\s*\{([^}]*)\}", source_text)
        if not match:
            return []
        props = []
        for part in match.group(1).split(","):
            part = part.strip()
            if not part or part.startswith("..."):
                continue
            name = part.split(":", 1)[0].split("=", 1)[0].strip()
            if re.match(r"^[A-Za-z_$][\w$]*$", name):
                props.append(name)
        return props

    def _extract_prop_passes(self, node, source: bytes, file_name: str, rendered: RenderedComponent) -> list[PropPass]:
        snippet = text_of(node, source)
        # Only inspect the opening tag to avoid accidentally reading attributes from nested children.
        opening = snippet.split(">", 1)[0]
        output = []
        for match in re.finditer(r"\b([A-Za-z_$][\w$-]*)\s*=\s*\{([^{}]+)\}", opening):
            prop_name, expression = match.group(1), match.group(2).strip()
            output.append(PropPass(file_name, rendered.line, rendered.enclosing_symbol, rendered.component_name, prop_name, expression))
        return output

    def _extract_rendered_component(self, node, source: bytes, file_name: str) -> RenderedComponent | None:
        # Parse the opening tag text. Capitalized JSX names represent user components.
        snippet = text_of(node, source)
        match = re.match(r"<\s*([A-Za-z_$][\w$]*)", snippet)
        if not match:
            return None
        component = match.group(1)
        if not component[:1].isupper():
            return None
        _fn_node, enclosing = enclosing_function(node, source)
        if not enclosing or enclosing == component:
            return None
        return RenderedComponent(file_name, line_of(node), enclosing, component)
