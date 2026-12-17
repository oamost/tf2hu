#!/usr/bin/env python3
"""Render docs/pipeline.mmd to docs/img/pipeline.png (Mermaid 11 from the CDN, 2x, Playwright Chromium).

Run from anywhere with the project's Playwright env:
    PLAYWRIGHT_BROWSERS_PATH=/data/project/tf2hu/thirdparty/pw_browsers \
      /data/project/tf2hu/thirdparty/pw_env/bin/python docs/render_pipeline.py
Needs network access to cdn.jsdelivr.net (the Mermaid script is loaded from the CDN).
"""
from __future__ import annotations

import argparse
import json
import os
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("TF2HU_DATA", "/data/project/tf2hu"))

HTML = """<!doctype html>
<html><head><meta charset="utf-8">
<style>html,body{margin:0;background:#0f1419;} #d{display:inline-block;padding:6px;background:#0f1419;width:max-content;} #d svg{max-width:none !important;}
.nodeLabel, .edgeLabel { line-height: 1.45; }
</style>
</head><body><div id="d"></div>
<script type="module">
import mermaid from 'https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs';
mermaid.initialize({startOnLoad: false, theme: 'base',
  flowchart: {useMaxWidth: false, htmlLabels: true, nodeSpacing: 18, rankSpacing: 34, padding: 8, diagramPadding: 8},
  themeVariables: {fontFamily: 'DejaVu Sans, Noto Sans, sans-serif', fontSize: '16px', lineColor: '#8b95a3',
                   primaryTextColor: '#e4e8ee', clusterBkg: 'transparent', clusterBorder: '#5b6674',
                   edgeLabelBackground: '#1b222c'}});
try {
  const src = __SRC__;
  const {svg} = await mermaid.render('pipeline', src);
  document.getElementById('d').innerHTML = svg;
  window.renderDone = 'ok';
} catch (e) {
  window.renderDone = 'error: ' + (e && e.message ? e.message : String(e));
}
</script></body></html>"""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--mmd", default=str(ROOT / "docs" / "pipeline.mmd"))
    ap.add_argument("--out", default=str(ROOT / "docs" / "img" / "pipeline.png"))
    ap.add_argument("--scale", type=float, default=2.0)
    args = ap.parse_args()

    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(DATA / "thirdparty" / "pw_browsers"))
    from playwright.sync_api import sync_playwright

    src = Path(args.mmd).read_text(encoding="utf-8")
    html = HTML.replace("__SRC__", json.dumps(src))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1600, "height": 1000}, device_scale_factor=args.scale)
        with tempfile.TemporaryDirectory() as td:
            page_file = Path(td) / "pipeline.html"
            page_file.write_text(html, encoding="utf-8")
            page.goto(page_file.as_uri(), wait_until="load")
        page.wait_for_function("window.renderDone !== undefined", timeout=90000)
        state = page.evaluate("window.renderDone")
        if state != "ok":
            browser.close()
            raise SystemExit(f"mermaid render failed: {state}")
        page.locator("#d").screenshot(path=str(out))
        browser.close()
    print(f"rendered {args.mmd} -> {out} ({out.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
