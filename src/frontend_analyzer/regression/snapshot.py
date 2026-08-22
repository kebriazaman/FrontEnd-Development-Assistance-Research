from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from frontend_analyzer.config import AnalyzerConfig


SEMANTIC_DOM_JS = r"""
() => {
  const selectors = [
    'h1','h2','h3','h4','h5','h6','p','span','li','button','a','input','select','textarea','table','th','td',
    'main','nav','section','article','img','[role]','[data-testid]','[aria-label]'
  ].join(',');
  const visible = (el) => {
    const style = getComputedStyle(el);
    const r = el.getBoundingClientRect();
    return style.visibility !== 'hidden' && style.display !== 'none' && r.width >= 0 && r.height >= 0;
  };
  const nodes = Array.from(document.querySelectorAll(selectors)).filter(visible);
  const counts = {};
  return nodes.map((el) => {
    const tag = el.tagName.toLowerCase();
    const role = el.getAttribute('role') || '';
    const testid = el.getAttribute('data-testid') || '';
    const id = el.id || '';
    const ariaLabel = el.getAttribute('aria-label') || '';
    const name = el.getAttribute('name') || '';
    const type = el.getAttribute('type') || '';
    const src = el.getAttribute('src') || '';
    const href = el.getAttribute('href') || '';
    const text = (el.innerText || el.value || el.alt || '').replace(/\s+/g, ' ').trim().slice(0, 500);
    const base = testid ? `testid:${testid}` : id ? `id:${id}` : ariaLabel ? `aria:${tag}:${ariaLabel}` : `tag:${tag}:${role}:${name}:${type}`;
    counts[base] = (counts[base] || 0) + 1;
    return { key: `${base}#${counts[base]}`, tag, role, testid, id, ariaLabel, name, type, src, href, text };
  });
}
"""

BODY_TEXT_JS = "() => (document.body && document.body.innerText ? document.body.innerText.replace(/\\s+/g, ' ').trim() : '')"

LAYOUT_JS = r"""
() => {
  const issues = [];
  const root = document.documentElement;
  if (root.scrollWidth > root.clientWidth + 2) {
    issues.push({kind: 'horizontal_overflow', scrollWidth: root.scrollWidth, clientWidth: root.clientWidth});
  }
  const selectors = 'h1,h2,h3,h4,h5,h6,button,a,input,select,textarea,table,[role],[data-testid]';
  for (const el of document.querySelectorAll(selectors)) {
    const r = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden') continue;
    if (r.right > window.innerWidth + 4 || r.left < -4) {
      issues.push({kind: 'offscreen_horizontal', tag: el.tagName.toLowerCase(), testid: el.getAttribute('data-testid') || '', text: (el.innerText || '').trim().slice(0,120), left: r.left, right: r.right});
    }
  }
  return issues;
}
"""


@dataclass(slots=True)
class SnapshotRequest:
    state: str
    page_url: str
    endpoint_path: str
    payload: Any
    status_code: int = 200


class BrowserSnapshotter:
    def __init__(self, config: AnalyzerConfig, project_root: Path):
        self.config = config
        self.project_root = project_root

    def capture(self, request: SnapshotRequest, output_dir: Path) -> dict[str, Any]:
        return asyncio.run(self._capture_async(request, output_dir))

    async def _capture_async(self, request: SnapshotRequest, output_dir: Path) -> dict[str, Any]:
        try:
            from playwright.async_api import async_playwright  # type: ignore
        except ImportError as exc:
            raise RuntimeError('Playwright is required for regression evaluation: pip install -e ".[regression]" then run: python -m playwright install chromium') from exc

        output_dir.mkdir(parents=True, exist_ok=True)
        console_errors: list[str] = []
        page_errors: list[str] = []
        response_seen = False
        route_pattern = self._route_pattern(request.endpoint_path)

        async with async_playwright() as p:
            browser_type = getattr(p, self.config.browser, None)
            if browser_type is None:
                raise RuntimeError(f"Unsupported Playwright browser: {self.config.browser}")
            browser = await browser_type.launch(headless=self.config.browser_headless)
            context = await browser.new_context(
                viewport={"width": self.config.viewport_width, "height": self.config.viewport_height}
            )
            page = await context.new_page()

            page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
            page.on("pageerror", lambda exc: page_errors.append(str(exc)))

            async def handler(route, _request):
                nonlocal response_seen
                response_seen = True
                if request.state == "loading":
                    await asyncio.sleep(self.config.loading_response_delay_ms / 1000.0)
                body = json.dumps(request.payload, ensure_ascii=False)
                await route.fulfill(
                    status=request.status_code,
                    content_type="application/json",
                    body=body,
                    headers={"Access-Control-Allow-Origin": "*"},
                )

            await page.route(route_pattern, handler)
            navigation_error = None
            try:
                await page.goto(request.page_url, wait_until="domcontentloaded", timeout=30000)
                if request.state == "loading":
                    await page.wait_for_timeout(self.config.loading_capture_ms)
                else:
                    try:
                        await page.wait_for_load_state("networkidle", timeout=5000)
                    except Exception:
                        pass
                    await page.wait_for_timeout(self.config.settle_ms)
            except Exception as exc:
                navigation_error = str(exc)

            screenshot = output_dir / "screenshot.png"
            try:
                await page.screenshot(path=str(screenshot), full_page=True)
            except Exception as exc:
                page_errors.append(f"screenshot: {exc}")

            try:
                dom = await page.evaluate(SEMANTIC_DOM_JS)
                body_text = await page.evaluate(BODY_TEXT_JS)
                layout_issues = await page.evaluate(LAYOUT_JS)
                html = await page.content()
            except Exception as exc:
                dom, body_text, layout_issues, html = [], "", [], ""
                page_errors.append(f"DOM capture: {exc}")

            accessibility = await self._axe_scan(page)
            result = {
                "state": request.state,
                "page_url": request.page_url,
                "route_pattern": route_pattern,
                "api_response_seen": response_seen,
                "navigation_error": navigation_error,
                "dom": dom,
                "body_text": body_text,
                "layout_issues": layout_issues,
                "console_errors": console_errors,
                "page_errors": page_errors,
                "accessibility": accessibility,
                "screenshot": str(screenshot),
            }
            (output_dir / "snapshot.json").write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
            (output_dir / "page.html").write_text(html, encoding="utf-8")
            await context.close()
            await browser.close()
            return result

    async def _axe_scan(self, page) -> dict[str, Any]:
        axe_path = self._resolve_axe_path()
        if not axe_path:
            return {"available": False, "violations": [], "reason": "axe-core/axe.min.js was not found."}
        try:
            await page.add_script_tag(path=str(axe_path))
            result = await page.evaluate("async () => await axe.run(document)")
            violations = []
            for item in result.get("violations", []):
                violations.append(
                    {
                        "id": item.get("id"),
                        "impact": item.get("impact"),
                        "description": item.get("description"),
                        "help": item.get("help"),
                        "nodes": [node.get("target") for node in item.get("nodes", [])],
                    }
                )
            return {"available": True, "violations": violations}
        except Exception as exc:
            return {"available": False, "violations": [], "reason": str(exc)}

    def _resolve_axe_path(self) -> Path | None:
        candidates = []
        if self.config.axe_core_path:
            candidates.append(Path(self.config.axe_core_path).expanduser())
        candidates.extend(
            [
                self.project_root / "node_modules" / "axe-core" / "axe.min.js",
                self.config.project_path / "node_modules" / "axe-core" / "axe.min.js",
            ]
        )
        for path in candidates:
            if path.exists():
                return path.resolve()
        return None

    @staticmethod
    def _route_pattern(endpoint_path: str) -> str:
        parsed = urlparse(endpoint_path)
        path = parsed.path if parsed.scheme else endpoint_path.split("?", 1)[0]
        # Replace normalized identifiers such as :id with a wildcard.
        path = re.sub(r":(?:id|uuid|mongoid)", "*", path)
        return f"**{path}*"
