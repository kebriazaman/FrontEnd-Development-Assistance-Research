from __future__ import annotations

from tree_sitter import Language, Parser
import tree_sitter_javascript as tsjavascript


JS_LANGUAGE = Language(tsjavascript.language())


class JavaScriptParser:
    def __init__(self) -> None:
        self.parser = Parser(JS_LANGUAGE)

    def parse(self, source: bytes):
        return self.parser.parse(source)
