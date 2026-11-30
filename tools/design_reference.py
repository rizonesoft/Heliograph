#!/usr/bin/env python3
"""Render the console design into the reference images the WPF parity tests compare against.

The design lives in design/console/source as Design Component pages (.dc.html). They need the
Design canvas runtime to render, which is not part of this repository: save it from the design
canvas (the file artifact-type/dc-runtime.js of the canvas named in design/console/README.md) and
pass its path with --runtime.

For every state in design/console/states.json this writes:
  design/console/reference/<id>.png   the rendered state, full page
  design/console/reference/<id>.json  every element that carries data-parity: its box, colours,
                                      border, font, the fonts its text was really drawn with, and its
                                      whole text, in document coordinates (the page scrolled to the top)

An action is a parity id to click, or ["set", "<parity id>", "<text>"] to type text into a field.
--check renders again and fails when a state's JSON or PNG bytes differ, or a state is missing or extra.

Pages are rendered with the Windows fonts the console uses (Segoe UI, Cascadia Code),
read from --fonts (default /mnt/c/Windows/Fonts), with web fonts blocked and every animation
stopped, so a beam is drawn at the start of its line, as the console draws it in a test.

  python3 tools/design_reference.py --runtime <dc-runtime.js>            write the references
  python3 tools/design_reference.py --runtime <dc-runtime.js> --check    exit 1 when a reference
                                                                          no longer matches source
Needs Python 3.12 and the playwright package with its Chromium.
"""
from __future__ import annotations

import argparse
import functools
import http.server
import json
import os
import shutil
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DESIGN = ROOT / "design" / "console"
FREEZE_CSS = "*,*::before,*::after{animation:none!important;transition:none!important;caret-color:transparent!important}"
CAPTURE_JS = """() => {
  const out = {};
  for (const el of document.querySelectorAll('[data-parity]')) {
    const r = el.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) continue;
    const cs = getComputedStyle(el);
    out[el.getAttribute('data-parity')] = {
      x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height),
      background: cs.backgroundColor, color: cs.color, opacity: cs.opacity,
      border: cs.borderTopWidth + ' ' + cs.borderTopStyle + ' ' + cs.borderTopColor, radius: cs.borderTopLeftRadius,
      font: cs.fontFamily.split(',')[0].replace(/["']/g, '').trim(), size: cs.fontSize, weight: cs.fontWeight,
      text: (el.innerText || el.value || '').replace(/\\s+/g, ' ').trim()
    };
  }
  return out;
}"""


def serve(folder: Path) -> http.server.ThreadingHTTPServer:
    class Handler(http.server.SimpleHTTPRequestHandler):
        def guess_type(self, path):
            return "image/svg+xml" if "/_blob/" in str(path) else super().guess_type(path)

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Handler, directory=str(folder)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def stage(runtime: Path, spec: dict, work: Path) -> None:
    for page in (DESIGN / "source").glob("*.dc.html"):
        shutil.copy2(page, work / page.name)
    shutil.copy2(runtime, work / "support.js")
    (work / "_blob").mkdir()
    for blob, rel in spec["blobs"].items():
        shutil.copy2(ROOT / rel, work / "_blob" / blob)


def font_config(fonts: Path, work: Path) -> Path:
    conf = work / "fonts.conf"
    conf.write_text(
        '<?xml version="1.0"?>\n<!DOCTYPE fontconfig SYSTEM "fonts.dtd">\n<fontconfig>\n'
        f"  <dir>{fonts}</dir>\n  <include ignore_missing=\"yes\">/etc/fonts/fonts.conf</include>\n"
        f"  <cachedir>{work / 'fontcache'}</cachedir>\n</fontconfig>\n",
        encoding="utf-8",
    )
    return conf


def resolved_fonts(page) -> dict:
    """The fonts Chromium really drew each parity element's own text with, read through DevTools, so a reference
    never claims a family that fell back to another."""
    cdp = page.context.new_cdp_session(page)
    cdp.send("DOM.enable")
    cdp.send("CSS.enable")
    root = cdp.send("DOM.getDocument", {"depth": -1})["root"]["nodeId"]
    found = {}
    for node in cdp.send("DOM.querySelectorAll", {"nodeId": root, "selector": "[data-parity]"})["nodeIds"]:
        attrs = cdp.send("DOM.getAttributes", {"nodeId": node})["attributes"]
        pid = dict(zip(attrs[::2], attrs[1::2])).get("data-parity")
        fonts = cdp.send("CSS.getPlatformFontsForNode", {"nodeId": node}).get("fonts", [])
        if pid and fonts:
            found[pid] = sorted({f["familyName"] for f in fonts})
    cdp.detach()
    return found


def render(spec: dict, base: str, out: Path, env: dict) -> dict:
    from playwright.sync_api import sync_playwright

    results = {}
    with sync_playwright() as p:
        browser = p.chromium.launch(env=env)
        try:
            for state in spec["states"]:
                width, height = state["viewport"]
                page = browser.new_page(viewport={"width": width, "height": height}, color_scheme=state["scheme"])
                page.route("**/fonts.googleapis.com/**", lambda route: route.abort())
                page.route("**/fonts.gstatic.com/**", lambda route: route.abort())
                errors: list[str] = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.goto(f"{base}/{state['page']}")
                page.wait_for_selector("[data-parity]")
                page.add_style_tag(content=FREEZE_CSS)
                page.wait_for_timeout(300)
                for action in state["actions"]:
                    if isinstance(action, list):  # ["set", "<parity id>", "<text>"]: typed text, as IValueProvider sets it
                        page.locator(f'[data-parity="{action[1]}"]').first.fill(action[2])
                    else:
                        page.locator(f'[data-parity="{action}"]').first.click()
                    page.wait_for_timeout(250)
                page.wait_for_timeout(1200)  # a timed action (Scan now) settles; nothing else moves
                if errors:
                    raise SystemExit(f"{state['id']}: the page failed: {errors[0]}")
                page.evaluate("() => window.scrollTo(0, 0)")  # boxes and pixels both in document coordinates
                page.wait_for_timeout(100)
                page.screenshot(path=str(out / f"{state['id']}.png"), full_page=True)
                size = page.evaluate("() => [document.documentElement.scrollWidth, document.documentElement.scrollHeight]")
                results[state["id"]] = {
                    "schema_version": 1, "state": state["id"], "page": state["page"], "scheme": state["scheme"],
                    "actions": state["actions"], "viewport": state["viewport"], "size": size,
                    "elements": page.evaluate(CAPTURE_JS),
                }
                fonts = resolved_fonts(page)
                for pid, used in fonts.items():
                    if pid in results[state["id"]]["elements"]:
                        results[state["id"]]["elements"][pid]["fonts_used"] = used
                page.close()
        finally:
            browser.close()
    return results


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--runtime", required=True, type=Path, help="the Design canvas runtime (dc-runtime.js)")
    ap.add_argument("--fonts", type=Path, default=Path("/mnt/c/Windows/Fonts"), help="folder holding the Windows fonts")
    ap.add_argument("--check", action="store_true", help="compare with the committed references instead of writing")
    args = ap.parse_args()
    if not args.runtime.is_file():
        print(f"design_reference: no runtime at {args.runtime}", file=sys.stderr)
        return 2
    for need in ("segoeui.ttf", "segoeuib.ttf", "seguisb.ttf", "CascadiaCode.ttf"):
        if not (args.fonts / need).is_file():
            print(f"design_reference: {need} is not in {args.fonts}", file=sys.stderr)
            return 2
    spec = json.loads((DESIGN / "states.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory(prefix="design-reference-") as tmp:
        work = Path(tmp)
        site = work / "site"
        site.mkdir()
        stage(args.runtime, spec, site)
        env = dict(os.environ, FONTCONFIG_FILE=str(font_config(args.fonts, work)))
        out = work / "out" if args.check else DESIGN / "reference"
        out.mkdir(parents=True, exist_ok=True)
        server = serve(site)
        try:
            results = render(spec, f"http://127.0.0.1:{server.server_address[1]}", out, env)
        finally:
            server.shutdown()
        drift = []
        for sid, data in results.items():
            target = DESIGN / "reference" / f"{sid}.json"
            text = json.dumps(data, indent=1, sort_keys=True) + "\n"
            if args.check:
                image, rendered = DESIGN / "reference" / f"{sid}.png", out / f"{sid}.png"
                same_json = target.is_file() and target.read_text(encoding="utf-8") == text
                same_png = image.is_file() and image.read_bytes() == rendered.read_bytes()
                if not (same_json and same_png):
                    drift.append(f"{sid} ({'json' if not same_json else ''}{' ' if not (same_json or same_png) else ''}{'png' if not same_png else ''})")
            else:
                tmp_file = target.with_suffix(".json.tmp")
                tmp_file.write_text(text, encoding="utf-8")
                os.replace(tmp_file, target)
        if args.check:
            known = {p.stem for p in (DESIGN / "reference").glob("*.json")} | {p.stem for p in (DESIGN / "reference").glob("*.png")}
            drift += sorted(known - set(results))
            for sid in drift:
                print(f"design_reference: {sid} differs from its source")
            return 1 if drift else 0
    print(f"design_reference: wrote {len(results)} states to {DESIGN / 'reference'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
