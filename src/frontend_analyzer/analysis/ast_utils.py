from __future__ import annotations

from typing import Iterable


def text_of(node, source: bytes) -> str:
    return source[node.start_byte : node.end_byte].decode("utf-8", errors="replace")


def walk(node) -> Iterable:
    stack = [node]
    while stack:
        current = stack.pop()
        yield current
        stack.extend(reversed(current.named_children))


def ancestors(node):
    current = node.parent
    while current is not None:
        yield current
        current = current.parent


def line_of(node) -> int:
    return int(node.start_point.row) + 1


def function_name(function_node, source: bytes) -> str | None:
    if function_node.type == "function_declaration":
        name = function_node.child_by_field_name("name")
        return text_of(name, source) if name else None
    if function_node.type in {"arrow_function", "function_expression"}:
        parent = function_node.parent
        if parent and parent.type == "variable_declarator":
            name = parent.child_by_field_name("name")
            return text_of(name, source) if name else None
        if parent and parent.type == "pair":
            key = parent.child_by_field_name("key")
            return text_of(key, source) if key else None
    if function_node.type == "method_definition":
        name = function_node.child_by_field_name("name")
        return text_of(name, source) if name else None
    return None


def enclosing_function(node, source: bytes):
    for ancestor in ancestors(node):
        if ancestor.type in {"function_declaration", "arrow_function", "function_expression", "method_definition"}:
            name = function_name(ancestor, source)
            if name:
                return ancestor, name
    return None, None


def is_jsx_context(node) -> tuple[bool, str | None]:
    element_name = None
    for ancestor in ancestors(node):
        if ancestor.type in {"jsx_expression", "jsx_element", "jsx_self_closing_element", "jsx_attribute"}:
            if ancestor.type in {"jsx_element", "jsx_self_closing_element"}:
                opening = ancestor.child_by_field_name("open_tag") or ancestor
                name = opening.child_by_field_name("name") if opening else None
                if name:
                    element_name = name.text.decode("utf-8", errors="replace")
            return True, element_name
    return False, None


def unwrap_expression(node):
    current = node
    while current and current.type in {"await_expression", "parenthesized_expression", "optional_chain"}:
        named = current.named_children
        if not named:
            break
        current = named[-1]
    return current


def member_chain(node, source: bytes) -> str | None:
    """Return a textual member chain such as order.amount.value or customer?.name."""
    node = unwrap_expression(node)
    if node is None:
        return None
    if node.type in {"identifier", "this"}:
        return text_of(node, source)
    if node.type == "member_expression":
        obj = node.child_by_field_name("object")
        prop = node.child_by_field_name("property")
        if not obj or not prop:
            named = node.named_children
            if len(named) >= 2:
                obj, prop = named[0], named[-1]
            else:
                return text_of(node, source)
        left = member_chain(obj, source) or text_of(obj, source)
        right = text_of(prop, source)
        return f"{left}.{right}"
    if node.type == "subscript_expression":
        obj = node.child_by_field_name("object")
        index = node.child_by_field_name("index")
        if obj and index:
            left = member_chain(obj, source) or text_of(obj, source)
            right = text_of(index, source).strip("'\"")
            return f"{left}.{right}"
    return None
