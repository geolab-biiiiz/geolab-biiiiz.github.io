#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
생활 계산 노트 — 정적 블로그 빌더 (표준 라이브러리만 사용, 의존성 0)

  blog-src/posts/*.md  +  blog-src/pages/*.md  ->  blog/**
  sitemap.xml(블로그 구간) · robots.txt · blog/feed.xml · blog/index.json 갱신

사용법
  python3 tools/build_blog.py              # 빌드 + 검사
  python3 tools/build_blog.py --quiet      # 조용히
  python3 tools/build_blog.py --base http://localhost:8099   # 로컬 미리보기용

글 추가 방법은 work/blog-guide.md 참고.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "blog-src"
OUT = ROOT / "blog"

KST = dt.timezone(dt.timedelta(hours=9))
TODAY = dt.datetime.now(KST).date()


# ----------------------------------------------------------------------------
# 유틸
# ----------------------------------------------------------------------------

def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def esc(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def slugify(text: str) -> str:
    text = text.strip().lower()
    text = re.sub(r"\s+", "-", text)
    text = re.sub(r"[^0-9a-z\-가-힣]+", "", text)
    return re.sub(r"-{2,}", "-", text).strip("-")


def ko_date(d: dt.date) -> str:
    return f"{d.year}년 {d.month}월 {d.day}일"


def parse_date(value: str) -> dt.date:
    value = (value or "").strip()
    if not value:
        return TODAY
    for fmt in ("%Y-%m-%d", "%Y.%m.%d", "%Y/%m/%d"):
        try:
            return dt.datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    return TODAY


# ----------------------------------------------------------------------------
# 프런트매터 (아주 단순한 YAML 부분집합)
#   key: value
#   key:
#     - 항목 | 보조값
# ----------------------------------------------------------------------------

def split_front_matter(text: str) -> tuple[dict, str]:
    if not text.startswith("---"):
        return {}, text
    lines = text.splitlines()
    meta: dict = {}
    end = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end = i
            break
    if end is None:
        return {}, text

    key = None
    for raw in lines[1:end]:
        if not raw.strip() or raw.strip().startswith("#"):
            continue
        if raw.startswith(("  ", "\t")) and raw.strip().startswith("- "):
            item = raw.strip()[2:].strip()
            if key:
                meta.setdefault(key, [])
                if not isinstance(meta[key], list):
                    meta[key] = [meta[key]]
                meta[key].append(item)
            continue
        if ":" in raw:
            key, value = raw.split(":", 1)
            key = key.strip()
            value = value.strip()
            if value == "":
                meta[key] = []
            elif value.startswith("[") and value.endswith("]"):
                meta[key] = [v.strip().strip("'\"") for v in value[1:-1].split(",") if v.strip()]
            else:
                meta[key] = value.strip().strip("'\"")
    return meta, "\n".join(lines[end + 1:])


def meta_list(meta: dict, key: str) -> list[str]:
    value = meta.get(key)
    if not value:
        return []
    if isinstance(value, str):
        return [v.strip() for v in value.split(",") if v.strip()]
    return [str(v).strip() for v in value]


# ----------------------------------------------------------------------------
# 마크다운 (지원 범위: h2~h4, 문단, 목록, 인용, 표, 코드, 차트, 이미지, hr)
# ----------------------------------------------------------------------------

INLINE_CODE = re.compile(r"(`[^`]+`)")
AFFILIATE_HOSTS = ("tpx.li", "klook.com", "travelpayouts.com", "partners.klook")


def _link(match: re.Match) -> str:
    """[텍스트](주소) → a 태그. 제휴 링크는 rel="sponsored"를 자동으로 붙인다."""
    text, url = match.group(1), match.group(2)
    if url.startswith("http") and any(host in url for host in AFFILIATE_HOSTS):
        return (f'<a href="{url}" rel="sponsored nofollow noopener" target="_blank">'
                f'{text}</a>')
    return f'<a href="{url}">{text}</a>'


def inline(text: str) -> str:
    pieces = INLINE_CODE.split(text)
    out = []
    for piece in pieces:
        if len(piece) > 1 and piece.startswith("`") and piece.endswith("`"):
            out.append("<code>" + esc(piece[1:-1]) + "</code>")
            continue
        s = esc(piece)
        s = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", _link, s)
        s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
        s = re.sub(r"==(.+?)==", r"<mark>\1</mark>", s)
        out.append(s)
    return "".join(out)


NUMERIC_RE = re.compile(r"^[~<\-]?[\d][\d,.~ ]*(원|kWh|kg|km|개|분|명|%|L)?(\s*/\s*kWh)?$")


def _is_numeric(text: str) -> bool:
    plain = re.sub(r"<[^>]+>", "", inline(text)).replace(" ", "")
    return bool(NUMERIC_RE.match(plain))


def render_table(rows: list[str]) -> str:
    def cells(line: str) -> list[str]:
        line = line.strip()
        if line.startswith("|"):
            line = line[1:]
        if line.endswith("|"):
            line = line[:-1]
        return [c.strip() for c in line.split("|")]

    header = cells(rows[0])
    body_rows = [cells(r) for r in rows[2:]]
    aligns = []
    for index, c in enumerate(cells(rows[1])):
        if c.startswith(":") and c.endswith(":"):
            aligns.append("center")
        elif c.endswith(":"):
            aligns.append("right")
        else:
            aligns.append("left")

    # 구분선이 없어도 숫자 열은 오른쪽 정렬 (모바일에서 읽기 좋게)
    for col in range(len(header)):
        values = [r[col] for r in body_rows if col < len(r) and r[col].strip()]
        if aligns[col] == "left" and values and \
                sum(1 for v in values if _is_numeric(v)) / len(values) >= 0.6:
            aligns[col] = "right"

    def cls(i: int) -> str:
        a = aligns[i] if i < len(aligns) else "left"
        if a == "right":
            return ' class="num"'
        if a == "center":
            return ' class="center"'
        return ""

    head = "".join(f"<th{cls(i)}>{inline(c)}</th>" for i, c in enumerate(header))
    body = []
    for cs in body_rows:
        tds = []
        for i in range(len(header)):
            val = cs[i] if i < len(cs) else ""
            tds.append(f"<td{cls(i)}>{inline(val)}</td>")
        body.append("<tr>" + "".join(tds) + "</tr>")
    table = (
        '<div class="table-wrap" tabindex="0" role="group">'
        "<table>"
        f"<thead><tr>{head}</tr></thead><tbody>{''.join(body)}</tbody></table>"
        "</div>"
    )
    if len(header) >= 4:
        table += '<p class="table-hint">표가 길면 좌우로 넘겨 보세요.</p>'
    return table


def render_chart(lines: list[str]) -> str:
    title = ""
    unit = ""
    note = ""
    max_value = None
    bars: list[tuple[str, float, str]] = []
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        low = line.lower()
        if low.startswith("title:"):
            title = line.split(":", 1)[1].strip()
            continue
        if low.startswith("unit:"):
            unit = line.split(":", 1)[1].strip()
            continue
        if low.startswith("note:"):
            note = line.split(":", 1)[1].strip()
            continue
        if low.startswith("max:"):
            try:
                max_value = float(line.split(":", 1)[1].strip())
            except ValueError:
                max_value = None
            continue
        parts = [p.strip() for p in line.split("|")]
        if len(parts) < 2:
            continue
        label = parts[0]
        raw_value = parts[1].replace(",", "")
        match = re.search(r"-?\d+(?:\.\d+)?", raw_value)
        if not match:
            continue
        value = float(match.group(0))
        flag = parts[2] if len(parts) > 2 else ""
        bars.append((label, value, flag))

    if not bars:
        return ""

    top = max_value or max(v for _, v, _ in bars)

    def fmt(v: float) -> str:
        if v == int(v):
            return f"{int(v):,}{unit}"
        return f"{v:,.1f}{unit}"

    rows = []
    for label, value, flag in bars:
        pct = 0 if top <= 0 else max(2.0, min(100.0, value / top * 100))
        klass = "chart-fill accent" if flag.lower() in ("accent", "highlight", "best") else "chart-fill"
        rows.append(
            '<div class="chart-row">'
            f'<div class="chart-head"><span class="chart-label">{inline(label)}</span>'
            f'<span class="chart-value">{fmt(value)}</span></div>'
            f'<div class="chart-track"><span class="{klass}" style="width:{pct:.1f}%"></span></div>'
            "</div>"
        )

    caption = f"<figcaption>{inline(title)}</figcaption>" if title else ""
    footer = f'<p class="chart-note">{inline(note)}</p>' if note else ""
    return f'<figure class="chart">{caption}<div class="chart-body">{"".join(rows)}</div>{footer}</figure>'


def render_markdown(md: str) -> tuple[str, list[tuple[int, str, str]]]:
    """(html, [(level, id, text)]) — id는 목차 링크용"""
    lines = md.splitlines()
    html: list[str] = []
    toc: list[tuple[int, str, str]] = []
    seen_ids: dict[str, int] = {}
    i = 0
    para: list[str] = []

    def flush_para() -> None:
        if para:
            text = " ".join(x.strip() for x in para).strip()
            if text:
                if text.startswith("<!--") and text.endswith("-->"):
                    html.append(text)
                else:
                    html.append(f"<p>{inline(text)}</p>")
            para.clear()

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        # 코드 펜스
        if stripped.startswith("```"):
            flush_para()
            lang = stripped[3:].strip().lower()
            block: list[str] = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                block.append(lines[i])
                i += 1
            i += 1
            if lang == "chart":
                html.append(render_chart(block))
            elif lang in ("html", "raw"):
                html.append("\n".join(block))
            else:
                html.append('<pre class="code"><code>' + esc("\n".join(block)) + "</code></pre>")
            continue

        # 표
        if stripped.startswith("|") and i + 1 < len(lines) and re.match(r"^\|?[\s:\-|]+\|?$", lines[i + 1].strip()):
            flush_para()
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(lines[i])
                i += 1
            html.append(render_table(rows))
            continue

        # 제목
        m = re.match(r"^(#{2,4})\s+(.*)$", stripped)
        if m:
            flush_para()
            level = len(m.group(1))
            text = m.group(2).strip()
            base = slugify(re.sub(r"[^\w가-힣\s-]", "", text)) or f"sec-{len(toc) + 1}"
            anchor = base
            if anchor in seen_ids:
                seen_ids[anchor] += 1
                anchor = f"{base}-{seen_ids[base]}"
            else:
                seen_ids[anchor] = 0
            html.append(f'<h{level} id="{anchor}">{inline(text)}</h{level}>')
            if level in (2, 3):
                toc.append((level, anchor, re.sub(r"[*`=]", "", text)))
            i += 1
            continue

        # 구분선
        if re.match(r"^-{3,}$", stripped):
            flush_para()
            html.append("<hr>")
            i += 1
            continue

        # 목록
        if re.match(r"^([-*]|\d+\.)\s+", stripped):
            flush_para()
            ordered = bool(re.match(r"^\d+\.", stripped))
            items: list[str] = []
            while i < len(lines) and re.match(r"^([-*]|\d+\.)\s+", lines[i].strip()):
                item = re.sub(r"^([-*]|\d+\.)\s+", "", lines[i].strip())
                items.append(f"<li>{inline(item)}</li>")
                i += 1
            tag = "ol" if ordered else "ul"
            html.append(f"<{tag}>" + "".join(items) + f"</{tag}>")
            continue

        # 인용 / 콜아웃
        if stripped.startswith(">"):
            flush_para()
            quote: list[str] = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                quote.append(lines[i].strip()[1:].strip())
                i += 1
            body = " ".join(q for q in quote if q)
            kind = ""
            m2 = re.match(r"^\[!(tip|warning|note)\]\s*(.*)$", body, re.I)
            if m2:
                kind = m2.group(1).lower()
                body = m2.group(2)
            cls = f"callout callout-{kind}" if kind else "callout"
            html.append(f'<div class="{cls}">{inline(body)}</div>')
            continue

        # 빈 줄
        if not stripped:
            flush_para()
            i += 1
            continue

        para.append(line)
        i += 1

    flush_para()
    return "\n".join(html), toc


# ----------------------------------------------------------------------------
# 페이지 템플릿
# ----------------------------------------------------------------------------

def cta_box(cfg: dict, title: str, text: str, href: str, label: str, note: str = "", compact: bool = False) -> str:
    note_html = f'<p class="cta-note">{inline(note)}</p>' if note else ""
    cls = "cta compact" if compact else "cta"
    return (
        f'<aside class="{cls}">'
        f'<div class="cta-text"><strong>{inline(title)}</strong><span>{inline(text)}</span>{note_html}</div>'
        f'<a class="cta-btn" href="{href}">{inline(label)} <span aria-hidden="true">→</span></a>'
        "</aside>"
    )


AD_SLOTS = {
    "ad-top": "글 상단 광고 자리",
    "ad-mid": "본문 중간 광고 자리",
    "ad-bottom": "글 하단 광고 자리",
}


def ad_slot(name: str) -> str:
    """광고 코드를 붙여 넣는 빈 컨테이너. 지금은 화면에 아무것도 그리지 않는다."""
    return (
        f'<div class="ad-slot" data-ad="{name}" aria-hidden="true">'
        f"<!-- {AD_SLOTS.get(name, name)}: 애드센스/애드핏 코드를 이 div 안에 넣으세요 -->"
        "</div>"
    )


def head(cfg: dict, title: str, desc: str, canonical: str, og_type: str, extra_ld: list[dict] | None = None) -> str:
    site = cfg["site_name"]
    full_title = title if title.endswith(site) else f"{title} | {site}"
    ld = extra_ld or []
    ld_html = "".join(
        '<script type="application/ld+json">' + json.dumps(item, ensure_ascii=False) + "</script>"
        for item in ld
    )
    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(full_title)}</title>
<meta name="description" content="{esc(desc)}">
<link rel="canonical" href="{canonical}">
<meta name="robots" content="index,follow,max-image-preview:large">
<meta name="theme-color" content="#2058d8">
<meta property="og:type" content="{og_type}">
<meta property="og:site_name" content="{esc(site)}">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(desc)}">
<meta property="og:url" content="{canonical}">
<meta property="og:locale" content="ko_KR">
<meta name="twitter:card" content="summary">
<link rel="alternate" type="application/rss+xml" title="{esc(site)}" href="/blog/feed.xml">
<link rel="stylesheet" href="/blog/assets/blog.css">
{ld_html}
</head>
"""


def header_html(cfg: dict, active: str = "") -> str:
    def nav(href: str, label: str, key: str) -> str:
        current = ' aria-current="page"' if key == active else ""
        return f'<a href="{href}"{current}>{label}</a>'

    return f"""<header class="site-header">
  <div class="wrap header-inner">
    <a class="logo" href="/blog/"><span class="logo-mark" aria-hidden="true">계</span>{esc(cfg["site_name"])}</a>
    <nav class="site-nav" aria-label="주요 메뉴">
      {nav("/blog/", "글", "blog")}
      {nav("https://geolab-biiiiz.github.io/webtools/", "계산기", "tools")}
      {nav("https://geolab-biiiiz.github.io/webtools/ev/", "전기차", "ev")}
      {nav("https://geolab-biiiiz.github.io/webtools/travel/", "여행", "travel")}
      {nav("/blog/about/", "소개", "about")}
    </nav>
  </div>
</header>
"""


def footer_html(cfg: dict) -> str:
    year = TODAY.year
    return f"""<footer class="site-footer">
  <div class="wrap footer-inner">
    <p class="footer-brand"><strong>{esc(cfg["site_name"])}</strong> — {esc(cfg["tagline"])}</p>
    <p class="footer-links">
      <a href="/blog/">글 전체</a> ·
      <a href="https://geolab-biiiiz.github.io/webtools/">계산기 모음</a> ·
      <a href="/blog/about/">소개</a> ·
      <a href="/blog/privacy/">개인정보처리방침</a> ·
      <a href="https://geolab-biiiiz.github.io/webtools/contact/">문의</a>
    </p>
    <p class="footer-note">{esc(cfg["disclaimer"])}</p>
    <p class="footer-copy">© {year} {esc(cfg["site_name"])}</p>
  </div>
</footer>
</body>
</html>
"""


# ----------------------------------------------------------------------------
# 글 / 페이지 로딩
# ----------------------------------------------------------------------------

def load_posts(cfg: dict, base: str) -> list[dict]:
    posts = []
    for path in sorted((SRC / "posts").glob("*.md")):
        meta, body = split_front_matter(read(path))
        title = meta.get("title", path.stem)
        slug = meta.get("slug") or slugify(path.stem)
        date = parse_date(meta.get("date", ""))
        body_html, toc = render_markdown(body)

        # 본문 마커 처리
        body_html = body_html.replace("<!-- ad -->", ad_slot("ad-mid"))
        cta = {
            "title": meta.get("cta_title", ""),
            "text": meta.get("cta_text", ""),
            "href": meta.get("cta_href", ""),
            "label": meta.get("cta_label", "계산기 열기"),
            "note": meta.get("cta_note", ""),
        }
        cta_mid = ""
        if cta["href"]:
            cta_mid = cta_box(cfg, cta["title"], cta["text"], cta["href"], cta["label"], cta["note"])
        body_html = body_html.replace("<!-- cta -->", cta_mid)

        text_only = re.sub(r"<[^>]+>", "", body_html)
        read_min = max(2, round(len(re.sub(r"\s", "", text_only)) / 500))

        posts.append({
            "path": path,
            "slug": slug,
            "title": title,
            "description": meta.get("description", ""),
            "category": meta.get("category", "생활 요금"),
            "tags": meta_list(meta, "tags"),
            "date": date,
            "updated": parse_date(meta.get("updated", meta.get("date", ""))),
            "keywords": meta_list(meta, "keywords"),
            "body": body_html,
            "toc": toc,
            "read_min": read_min,
            "url": f"{base}/blog/{slug}/",
            "cta": cta,
            "faq": [item for item in (meta.get("faq") or []) if "|" in item],
            "sources": [item for item in (meta.get("sources") or []) if "|" in item],
            "summary_extra": meta.get("summary_extra", ""),
        })
    posts.sort(key=lambda p: (p["date"], p["slug"]), reverse=True)
    return posts


def load_pages(base: str) -> list[dict]:
    pages = []
    for path in sorted((SRC / "pages").glob("*.md")):
        meta, body = split_front_matter(read(path))
        slug = meta.get("slug") or slugify(path.stem)
        body_html, toc = render_markdown(body)
        pages.append({
            "slug": slug,
            "title": meta.get("title", path.stem),
            "description": meta.get("description", ""),
            "updated": parse_date(meta.get("updated", "")),
            "body": body_html,
            "url": f"{base}/blog/{slug}/",
            "noindex": str(meta.get("noindex", "")).lower() == "true",
        })
    return pages


def sources_block(sources: list[str]) -> str:
    if not sources:
        return ""
    items = []
    for i, raw in enumerate(sources, 1):
        label, _, url = raw.partition("|")
        label = label.strip()
        url = url.strip()
        if url:
            items.append(f'<li><a href="{url}" rel="nofollow noopener" target="_blank">{inline(label)}</a></li>')
        else:
            items.append(f"<li>{inline(label)}</li>")
    return (
        '<section class="sources" aria-labelledby="sources-title">'
        '<h2 id="sources-title">자료 출처</h2>'
        f'<ol>{"".join(items)}</ol>'
        '<p class="sources-note">요금·제도는 바뀔 수 있습니다. 결제·예약 전에는 운영기관의 현행 안내를 확인하세요.</p>'
        "</section>"
    )


def faq_block(faq: list[str]) -> str:
    if not faq:
        return ""
    items = []
    for raw in faq:
        q, _, a = raw.partition("|")
        items.append(
            f'<details class="faq-item"><summary>{inline(q.strip())}</summary>'
            f"<div>{inline(a.strip())}</div></details>"
        )
    return (
        '<section class="faq" aria-labelledby="faq-title">'
        '<h2 id="faq-title">자주 묻는 질문</h2>'
        f'{"".join(items)}</section>'
    )


def toc_block(toc: list[tuple[int, str, str]]) -> str:
    items = [t for t in toc if t[0] == 2]
    if len(items) < 3:
        return ""
    links = "".join(f'<li><a href="#{anchor}">{esc(text)}</a></li>' for _, anchor, text in items)
    return f'<nav class="toc" aria-label="목차"><p class="toc-title">목차</p><ol>{links}</ol></nav>'


def render_post(post: dict, cfg: dict, posts: list[dict]) -> str:
    index = posts.index(post)
    newer = posts[index - 1] if index > 0 else None
    older = posts[index + 1] if index + 1 < len(posts) else None

    nav_links = []
    if newer:
        nav_links.append(f'<a class="post-nav-item" href="/blog/{newer["slug"]}/"><span>다음 글</span><strong>{esc(newer["title"])}</strong></a>')
    if older:
        nav_links.append(f'<a class="post-nav-item" href="/blog/{older["slug"]}/"><span>이전 글</span><strong>{esc(older["title"])}</strong></a>')

    tags_html = "".join(f'<span class="tag">{esc(t)}</span>' for t in post["tags"])

    top_cta = ""
    if post["cta"]["href"]:
        top_cta = cta_box(
            cfg,
            post["cta"]["title"] or "계산기로 바로 확인",
            post["cta"]["text"],
            post["cta"]["href"],
            post["cta"]["label"],
            compact=True,
        )

    bottom_cta = ""
    if post["cta"]["href"]:
        bottom_cta = cta_box(
            cfg,
            post["cta"]["title"] or "내 숫자로 계산해 보기",
            post["cta"]["text"],
            post["cta"]["href"],
            post["cta"]["label"],
            post["cta"].get("note", ""),
        )

    ld_article = {
        "@context": "https://schema.org",
        "@type": "BlogPosting",
        "headline": post["title"],
        "description": post["description"],
        "datePublished": post["date"].isoformat(),
        "dateModified": post["updated"].isoformat(),
        "inLanguage": "ko-KR",
        "mainEntityOfPage": {"@type": "WebPage", "@id": post["url"]},
        "author": {"@type": "Organization", "name": cfg["site_name"], "url": cfg["base_url"] + "/blog/about/"},
        "publisher": {"@type": "Organization", "name": cfg["site_name"]},
        "keywords": ", ".join(post["keywords"] or post["tags"]),
        "articleSection": post["category"],
    }
    extra_ld = [ld_article]
    if post["faq"]:
        extra_ld.append({
            "@context": "https://schema.org",
            "@type": "FAQPage",
            "mainEntity": [
                {
                    "@type": "Question",
                    "name": q.partition("|")[0].strip(),
                    "acceptedAnswer": {"@type": "Answer", "text": q.partition("|")[2].strip()},
                }
                for q in post["faq"]
            ],
        })

    return (
        head(cfg, post["title"], post["description"], post["url"], "article", extra_ld)
        + "<body>\n"
        + header_html(cfg, "blog")
        + f"""<main class="wrap article">
  <nav class="crumbs" aria-label="위치"><a href="/blog/">글 목록</a><span aria-hidden="true">›</span><span>{esc(post["category"])}</span></nav>
  <article>
    <h1>{inline(post["title"])}</h1>
    <p class="post-meta">
      <time datetime="{post["date"].isoformat()}">{ko_date(post["date"])}</time>
      <span aria-hidden="true">·</span><span>{esc(post["category"])}</span>
      <span aria-hidden="true">·</span><span>약 {post["read_min"]}분</span>
    </p>
    <p class="lead">{inline(post["description"])}</p>
    {top_cta}
    {ad_slot("ad-top")}
    {toc_block(post["toc"])}
    <div class="post-body">
    {post["body"]}
    </div>
    {ad_slot("ad-bottom")}
    {bottom_cta}
    {faq_block(post["faq"])}
    {sources_block(post["sources"])}
    <div class="tag-row">{tags_html}</div>
  </article>
  <nav class="post-nav" aria-label="다른 글">{"".join(nav_links)}</nav>
</main>
"""
        + footer_html(cfg)
    )


def render_index(posts: list[dict], pages: list[dict], cfg: dict) -> str:
    cards = []
    for post in posts:
        tags = "".join(f'<span class="tag">{esc(t)}</span>' for t in post["tags"][:3])
        cards.append(f"""    <li class="card">
      <a href="/blog/{post["slug"]}/">
        <p class="card-meta">{ko_date(post["date"])} · {esc(post["category"])} · 약 {post["read_min"]}분</p>
        <h2>{inline(post["title"])}</h2>
        <p class="card-desc">{inline(post["description"])}</p>
        <div class="tag-row">{tags}</div>
      </a>
    </li>""")

    ld = [{
        "@context": "https://schema.org",
        "@type": "Blog",
        "name": cfg["site_name"],
        "description": cfg["description"],
        "url": cfg["base_url"] + "/blog/",
        "inLanguage": "ko-KR",
        "blogPost": [
            {"@type": "BlogPosting", "headline": p["title"], "url": p["url"],
             "datePublished": p["date"].isoformat()}
            for p in posts
        ],
    }]

    return (
        head(cfg, cfg["site_name"], cfg["description"], cfg["base_url"] + "/blog/", "website", ld)
        + "<body>\n"
        + header_html(cfg, "blog")
        + f"""<main class="wrap">
  <section class="hero">
    <p class="eyebrow">{esc(cfg["tagline"])}</p>
    <h1>{esc(cfg["site_name"])}</h1>
    <p class="hero-lead">{inline(cfg["description"])}</p>
    <p class="hero-tools">요금표로 직접 계산해 보려면 <a href="https://geolab-biiiiz.github.io/webtools/">생활 계산기</a>를 쓰세요. 회원가입 없이 무료입니다.</p>
  </section>
  {ad_slot("ad-top")}
  <ul class="card-list">
{chr(10).join(cards)}
  </ul>
  <section class="home-about">
    <h2>이 블로그에서 하는 일</h2>
    <p>{inline(cfg["about_short"])}</p>
    <p><a href="/blog/about/">소개 더 보기 →</a></p>
  </section>
  <section class="home-tools">
    <h2>바로 써 보는 계산기</h2>
    <div class="tool-grid">
      <a href="https://geolab-biiiiz.github.io/webtools/ev/"><strong>전기차 충전요금</strong><span>충전 단가·월 충전비 비교</span></a>
      <a href="https://geolab-biiiiz.github.io/webtools/travel/"><strong>여행 환율·공항 이동</strong><span>환전 수수료·공항 가는 길 비용</span></a>
      <a href="https://geolab-biiiiz.github.io/webtools/parking/"><strong>주차 요금</strong><span>인천공항·공영주차장 요금</span></a>
    </div>
  </section>
</main>
"""
        + footer_html(cfg)
    )


def render_page(page: dict, cfg: dict) -> str:
    ld = [{
        "@context": "https://schema.org",
        "@type": "WebPage",
        "name": page["title"],
        "url": page["url"],
        "description": page["description"],
        "inLanguage": "ko-KR",
    }]
    body = head(cfg, page["title"], page["description"], page["url"], "website", ld) + "<body>\n"
    body += header_html(cfg, "about" if page["slug"] == "about" else "")
    body += f"""<main class="wrap article page">
  <nav class="crumbs" aria-label="위치"><a href="/blog/">글 목록</a><span aria-hidden="true">›</span><span>{inline(page["title"])}</span></nav>
  <h1>{inline(page["title"])}</h1>
  <p class="post-meta"><time datetime="{page["updated"].isoformat()}">최종 수정 {ko_date(page["updated"])}</time></p>
  <div class="post-body">
  {page["body"]}
  </div>
</main>
"""
    return body + footer_html(cfg)


# ----------------------------------------------------------------------------
# 부속 파일: 피드, 인덱스 JSON, 사이트맵, 로봇
# ----------------------------------------------------------------------------

def render_feed(posts: list[dict], cfg: dict) -> str:
    items = []
    for post in posts:
        pub = dt.datetime.combine(post["date"], dt.time(9, 0), tzinfo=KST)
        items.append(f"""    <item>
      <title>{esc(post["title"])}</title>
      <link>{post["url"]}</link>
      <guid isPermaLink="true">{post["url"]}</guid>
      <pubDate>{pub.strftime("%a, %d %b %Y %H:%M:%S +0900")}</pubDate>
      <description>{esc(post["description"])}</description>
    </item>""")
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">
  <channel>
    <title>{esc(cfg["site_name"])}</title>
    <link>{cfg["base_url"]}/blog/</link>
    <description>{esc(cfg["description"])}</description>
    <language>ko</language>
    <lastBuildDate>{dt.datetime.now(KST).strftime("%a, %d %b %Y %H:%M:%S +0900")}</lastBuildDate>
    <atom:link href="{cfg["base_url"]}/blog/feed.xml" rel="self" type="application/rss+xml"/>
{chr(10).join(items)}
  </channel>
</rss>
"""


def render_index_json(posts: list[dict], cfg: dict) -> str:
    data = {
        "site": cfg["site_name"],
        "base_url": cfg["base_url"],
        "generated": dt.datetime.now(KST).isoformat(timespec="seconds"),
        "count": len(posts),
        "posts": [
            {
                "slug": p["slug"],
                "title": p["title"],
                "date": p["date"].isoformat(),
                "updated": p["updated"].isoformat(),
                "category": p["category"],
                "tags": p["tags"],
                "description": p["description"],
                "url": p["url"],
                "source": str(p["path"].relative_to(ROOT)),
            }
            for p in posts
        ],
    }
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


BLOG_START = "  <!-- blog:start — tools/build_blog.py가 자동으로 채웁니다 (직접 수정 금지) -->"
BLOG_END = "  <!-- blog:end -->"


def update_sitemap(posts: list[dict], pages: list[dict], cfg: dict) -> None:
    base = cfg["base_url"].rstrip("/")
    path = ROOT / "sitemap.xml"
    text = read(path) if path.exists() else (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n</urlset>\n'
    )

    entries = [
        (f"{base}/blog/", TODAY.isoformat(), "daily", "0.9"),
        (f"{base}/blog/about/", TODAY.isoformat(), "monthly", "0.4"),
    ]
    for post in posts:
        entries.append((post["url"], post["updated"].isoformat(), "monthly", "0.8"))
    entries.append((f"{base}/blog/privacy/", TODAY.isoformat(), "yearly", "0.2"))

    block = [BLOG_START]
    for loc, lastmod, freq, prio in entries:
        block.append(f"  <url>\n    <loc>{loc}</loc>\n    <lastmod>{lastmod}</lastmod>"
                     f"\n    <changefreq>{freq}</changefreq>\n    <priority>{prio}</priority>\n  </url>")
    block.append(BLOG_END)
    block_text = "\n".join(block)

    if BLOG_START in text and BLOG_END in text:
        text = re.sub(re.escape(BLOG_START) + r".*?" + re.escape(BLOG_END), block_text, text, flags=re.S)
    else:
        text = text.replace("</urlset>", block_text + "\n</urlset>")

    path.write_text(text, encoding="utf-8")


def update_robots(cfg: dict) -> None:
    path = ROOT / "robots.txt"
    text = read(path) if path.exists() else ""
    base = cfg["base_url"].rstrip("/")

    lines = ["User-agent: *", "Allow: /", "Disallow: /404.html", "", "Sitemap: " + base + "/sitemap.xml", ""]
    path.write_text("\n".join(lines), encoding="utf-8")


# ----------------------------------------------------------------------------
# 검사
# ----------------------------------------------------------------------------

PERSONAL_PATTERNS = [
    (r"01[016789][-\s]?\d{3,4}[-\s]?\d{4}", "휴대폰 번호로 보이는 숫자"),
    (r"\b\d{6}[-\s]?[1-4]\d{6}\b", "주민등록번호로 보이는 숫자"),
    (r"[\w.+-]+@(?:gmail|naver|daum|hanmail|kakao)\.com", "개인 메일 주소로 보이는 문자열"),
]


def check_output(posts: list[dict], pages: list[dict], verbose: bool = True) -> list[str]:
    problems: list[str] = []
    html_files = list(OUT.rglob("*.html"))

    # 1) 내부 링크 존재 여부
    for f in html_files:
        text = read(f)
        for href in re.findall(r'href="(/[^"#?]*)"', text):
            if href.startswith("//") or href == "/":
                target = ROOT / "index.html"
            else:
                clean = href.lstrip("/")
                target = ROOT / clean
                if target.is_dir() or clean == "" or href.endswith("/"):
                    target = ROOT / clean / "index.html"
            if not target.exists():
                problems.append(f"끊긴 내부 링크: {f.relative_to(ROOT)} -> {href}")

    # 2) 개인정보 패턴
    for f in html_files + [OUT / "feed.xml", OUT / "index.json"]:
        if not f.exists():
            continue
        text = read(f)
        for pattern, label in PERSONAL_PATTERNS:
            for match in re.finditer(pattern, text):
                problems.append(f"개인정보 의심({label}): {f.relative_to(ROOT)} -> {match.group(0)}")

    # 3) 필수 메타
    for post in posts:
        page = OUT / post["slug"] / "index.html"
        if not page.exists():
            problems.append(f"글 페이지 없음: {post['slug']}")
            continue
        text = read(page)
        for needle in ('rel="canonical"', "application/ld+json", "<h1>"):
            if needle not in text:
                problems.append(f"필수 요소 누락({needle}): {post['slug']}")

    if verbose:
        print(f"  검사: html {len(html_files)}개, 글 {len(posts)}편, 문제 {len(problems)}건")
        for p in problems:
            print("   ! " + p)
    return problems


# ----------------------------------------------------------------------------
# 메인
# ----------------------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="", help="canonical 기준 주소 (기본: config.json)")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    cfg = json.loads(read(SRC / "config.json"))
    if args.base:
        cfg["base_url"] = args.base.rstrip("/")
    base = cfg["base_url"].rstrip("/")

    posts = load_posts(cfg, base)
    pages = load_pages(base)

    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "assets").mkdir(parents=True, exist_ok=True)

    (OUT / "index.html").write_text(render_index(posts, pages, cfg), encoding="utf-8")
    for post in posts:
        d = OUT / post["slug"]
        d.mkdir(parents=True, exist_ok=True)
        (d / "index.html").write_text(render_post(post, cfg, posts), encoding="utf-8")
    for page in pages:
        d = OUT / page["slug"]
        d.mkdir(parents=True, exist_ok=True)
        (d / "index.html").write_text(render_page(page, cfg), encoding="utf-8")

    (OUT / "feed.xml").write_text(render_feed(posts, cfg), encoding="utf-8")
    (OUT / "index.json").write_text(render_index_json(posts, cfg), encoding="utf-8")
    update_sitemap(posts, pages, cfg)
    update_robots(cfg)

    if not args.quiet:
        print(f"빌드 완료: 글 {len(posts)}편, 페이지 {len(pages)}개 → {OUT.relative_to(ROOT)}/")
        for post in posts:
            print(f"  · /blog/{post['slug']}/  ({post['date'].isoformat()})")
    problems = check_output(posts, pages, verbose=not args.quiet)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
