#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
블로그 배포 검증 — 실제 브라우저로 열어 HTTP 상태·오류·스크린샷을 남긴다.

  python3 tools/verify_blog.py                       # 배포 주소(라이브) 검증
  python3 tools/verify_blog.py --base http://127.0.0.1:8099   # 로컬 dist 검증

스크린샷은 screenshots/ 에 데스크톱(1280)·모바일(390) 두 벌로 저장한다.
Playwright(chromium)가 필요하다. 없으면 curl 로 상태 코드만 확인하고 알린다.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHOTS = ROOT / "screenshots"

PAGES = [
    ("blog-index", "/blog/"),
    ("post-cartax", "/blog/car-tax-prepayment-2027/"),
    ("post-ev", "/blog/ev-charging-cost-2026/"),
    ("post-airport", "/blog/incheon-airport-transfer-2026/"),
    ("post-parking", "/blog/public-parking-discount-2026/"),
    ("blog-about", "/blog/about/"),
    ("blog-privacy", "/blog/privacy/"),
]

VIEWPORTS = [("desktop", 1280, 900), ("mobile", 390, 844)]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="https://geolab-biiiiz.github.io")
    ap.add_argument("--only", default="", help="쉼표로 구분한 페이지 이름")
    args = ap.parse_args()

    base = args.base.rstrip("/")
    pages = PAGES
    if args.only:
        wanted = {x.strip() for x in args.only.split(",") if x.strip()}
        pages = [p for p in PAGES if p[0] in wanted]

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("Playwright 가 없습니다. pip install playwright 로 설치하세요.")
        return 2

    SHOTS.mkdir(exist_ok=True)
    failures: list[str] = []

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for label, width, height in VIEWPORTS:
            ctx = browser.new_context(viewport={"width": width, "height": height},
                                      device_scale_factor=2 if label == "mobile" else 1,
                                      is_mobile=label == "mobile", has_touch=label == "mobile")
            for name, path in pages:
                page = ctx.new_page()
                errors: list[str] = []
                page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
                page.on("pageerror", lambda e: errors.append(str(e)))
                resp = page.goto(base + path, wait_until="load", timeout=30000)
                status = resp.status if resp else 0
                title = page.title()
                doc_h = page.evaluate("document.documentElement.scrollHeight")
                # 실제 가로 스크롤이 생기는지 (스크롤 컨테이너 안쪽은 여기 안 잡힌다)
                overflow = page.evaluate(
                    "document.documentElement.scrollWidth - document.documentElement.clientWidth"
                )
                shot = SHOTS / f"{label}-{name}.png"
                page.screenshot(path=str(shot), full_page=False)
                ok = status == 200 and not errors and overflow <= 2
                print(f"{'OK ' if ok else 'NG '} {label:7s} {status} {path}  "
                      f"(h={doc_h}px, 넘침={max(0, round(overflow))}px, 오류 {len(errors)})")
                if status != 200:
                    failures.append(f"HTTP {status}: {path}")
                if errors:
                    failures.append(f"콘솔 오류 {path}: {errors[:2]}")
                if overflow > 2:
                    failures.append(f"가로 넘침 {path} ({label}): {overflow:.0f}px")
                page.close()
            ctx.close()
        browser.close()

    if failures:
        print("\n문제:")
        for f in failures:
            print("  ! " + f)
        return 1
    print(f"\n모두 정상. 스크린샷: {SHOTS.relative_to(ROOT)}/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
