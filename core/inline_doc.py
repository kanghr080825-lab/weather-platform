"""같은 서버의 정적 HTML 문서를 iframe 없이 플랫폼 페이지 안에 넣는다.

- 문서의 <style> 과 외부 stylesheet 는 SCOPE 아래로 가둔다 (플랫폼 CSS 와 섞이지 않게).
- <head> 의 스크립트와 <body> 의 내용을 그대로 옮긴다. 상대 경로 스크립트는 static 주소로 바꾼다.
- <main> 은 <div class="lx-main"> 으로 바꾼다 (플랫폼의 <main> 과 중첩되지 않게).
"""
import re
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

SCOPE = ".lx-doc"  # 템플릿에서 이 클래스를 가진 <div> 로 감싼다

HEAD_RE = re.compile(r"<head\b[^>]*>(.*?)</head>", re.S | re.I)
BODY_RE = re.compile(r"<body\b[^>]*>(.*)</body>", re.S | re.I)
STYLE_RE = re.compile(r"<style\b[^>]*>(.*?)</style>", re.S | re.I)
SCRIPT_RE = re.compile(r"<script\b[^>]*>.*?</script>", re.S | re.I)
LINK_CSS_RE = re.compile(r'<link\b[^>]*\brel="stylesheet"[^>]*\bhref="([^"]+)"[^>]*>', re.I)
COMMENT_RE = re.compile(r"/\*.*?\*/", re.S)
MAIN_OPEN_RE = re.compile(r"<main\b([^>]*)>", re.I)
MAIN_CLOSE_RE = re.compile(r"</main\s*>", re.I)
RELATIVE_SRC_RE = re.compile(r'(<script\b[^>]*\bsrc=")(?!https?:|/)([^"]+)"', re.I)


class InlineDoc(NamedTuple):
    css: str   # SCOPE 아래로 가둔 스타일
    html: str  # <head> 스크립트 + <body> 내용


def _scope_sel(sel):
    if sel in (":root", "html", "body"):
        return SCOPE
    if sel == "main":
        return f"{SCOPE} .lx-main"
    m = re.match(r"(:root|html|body)\b", sel)
    if m:  # 예: "body > div"
        return SCOPE + sel[m.end():]
    return f"{SCOPE} {sel}"


def scope_css(css):
    """규칙의 선택자 앞에 SCOPE 를 붙인다. @media·@supports 는 안쪽 규칙까지, @keyframes 등은 그대로 둔다."""
    out, i = [], 0
    while True:
        j = css.find("{", i)
        if j < 0:
            break
        prelude = css[i:j].strip()
        depth, k = 0, j
        while k < len(css):
            if css[k] == "{":
                depth += 1
            elif css[k] == "}":
                depth -= 1
                if depth == 0:
                    break
            k += 1
        block = css[j + 1:k]
        if prelude.startswith(("@media", "@supports")):
            out.append(f"{prelude}{{{scope_css(block)}}}")
        elif prelude.startswith("@"):
            out.append(f"{prelude}{{{block}}}")
        else:
            sels = [_scope_sel(s.strip()) for s in prelude.split(",") if s.strip()]
            out.append(f"{', '.join(sels)}{{{block}}}")
        i = k + 1
    return "".join(out)


def _rewrite_body(html, static_prefix):
    html = STYLE_RE.sub("", html)
    html = MAIN_OPEN_RE.sub(lambda m: f'<div class="lx-main"{m.group(1)}>', html)
    html = MAIN_CLOSE_RE.sub("</div>", html)
    if static_prefix:
        html = RELATIVE_SRC_RE.sub(lambda m: f'{m.group(1)}{static_prefix}{m.group(2)}"', html)
    return html


@lru_cache(maxsize=None)
def inline_page(path, static_prefix=""):
    """정적 HTML 문서(path)를 iframe 없이 넣을 수 있게 (css, html) 로 나눈다.
    static_prefix 가 있으면 상대 경로 <script src> 를 그 주소 아래로 바꾼다."""
    path = Path(path)
    text = path.read_text(encoding="utf-8")
    head = HEAD_RE.search(text)
    head_html = head.group(1) if head else ""
    body = BODY_RE.search(text)
    body_html = body.group(1) if body else text

    css_parts = []
    for href in LINK_CSS_RE.findall(head_html):
        if "://" not in href and not href.startswith("/"):
            css_parts.append((path.parent / href).read_text(encoding="utf-8"))
    css_parts += STYLE_RE.findall(head_html) + STYLE_RE.findall(body_html)
    css = scope_css("\n".join(COMMENT_RE.sub("", part) for part in css_parts))

    scripts = "".join(SCRIPT_RE.findall(head_html))
    return InlineDoc(css=css, html=scripts + _rewrite_body(body_html, static_prefix))
