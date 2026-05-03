#!/usr/bin/env python3
"""
Mirror www.linguafrancainstitute.com (Weebly) into static files under ./site/
Preserves visible text; rewrites mirrored asset URLs to relative paths.
"""
from __future__ import annotations

import os
import re
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlparse, urlunparse

import urllib.request

from bs4 import BeautifulSoup
from bs4 import XMLParsedAsHTMLWarning
import warnings

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)

SITE_ORIGIN = "https://www.linguafrancainstitute.com"
SITEMAP_URL = f"{SITE_ORIGIN}/sitemap.xml"
OUTPUT = Path(__file__).resolve().parent / "site"
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)

MIRROR_HOSTS = {
    "www.linguafrancainstitute.com",
    "cdn1.editmysite.com",
    "cdn2.editmysite.com",
    "cdn3.editmysite.com",
    "cdn4.editmysite.com",
    "fonts.googleapis.com",
    "fonts.gstatic.com",
    "ajax.googleapis.com",
}


def normalize_site_page_url(url: str) -> str:
    p = urlparse(urljoin(SITE_ORIGIN + "/", url.strip()))
    path = p.path or "/"
    if path.endswith("/"):
        path = path.rstrip("/") or "/"
    return urlunparse(("https", "www.linguafrancainstitute.com", path, "", "", ""))


def asset_canonical_key(url: str) -> str:
    p = urlparse(url)
    path = p.path or "/"
    return urlunparse(("https", p.netloc.lower(), path, "", "", ""))


def storage_key(url: str) -> str:
    """Canonical URL for dedupe + output path mapping."""
    if url.startswith("//"):
        url = "https:" + url
    p = urlparse(url)
    host = p.netloc.lower()
    path = p.path or "/"
    if host == "www.linguafrancainstitute.com":
        ext = os.path.splitext(path)[1].lower()
        if ext in (".html", ".htm") or path_needs_index(path):
            return normalize_site_page_url(url)
        return asset_canonical_key(url)
    if host == "fonts.googleapis.com":
        return urlunparse(("https", host, path, "", p.query, ""))
    if host == "ajax.googleapis.com":
        return asset_canonical_key(url)
    return asset_canonical_key(url)


def is_mirrorable(url: str) -> bool:
    p = urlparse(url)
    if p.scheme in ("mailto", "tel", "javascript", "data", ""):
        return False
    if not p.netloc:
        return False
    host = p.netloc.lower()
    return host in MIRROR_HOSTS or host.endswith(".editmysite.com")


def skip_download_url(url: str) -> bool:
    p = urlparse(url)
    path = (p.path or "").lower()
    return "/cdn-cgi/l/email-protection" in path


def decode_cf_email(hex_blob: str) -> str:
    """Decode Cloudflare `data-cfemail` hex payload (same algorithm as email-decode.min.js)."""
    if len(hex_blob) < 3 or len(hex_blob) % 2 == 1:
        raise ValueError("invalid cfemail payload")
    key = int(hex_blob[:2], 16)
    chars = []
    for i in range(2, len(hex_blob), 2):
        chars.append(chr(int(hex_blob[i : i + 2], 16) ^ key))
    return "".join(chars)


def skip_rewrite_url_raw(raw: str) -> bool:
    low = raw.lower()
    return "cdn-cgi" in low


def path_needs_index(path: str) -> bool:
    base = os.path.basename(path.rstrip("/"))
    if not base:
        return True
    if "." not in base:
        return True
    return False


def url_to_local_rel_parts(storage_url: str) -> tuple[str, ...]:
    p = urlparse(storage_url)
    host = p.netloc.lower()
    path_only = (p.path or "/").split("?")[0]

    if host == "www.linguafrancainstitute.com":
        prefix: tuple[str, ...] = ()
    elif host in MIRROR_HOSTS or host.endswith(".editmysite.com"):
        prefix = (host,)
    else:
        raise ValueError(f"unsupported host {host}")

    if host == "fonts.googleapis.com":
        slug = (p.path or "/").strip("/").replace("/", "_") or "root"
        if p.query:
            qsafe = re.sub(r"[^a-zA-Z0-9]+", "-", p.query).strip("-")[:180]
            fname = f"{slug}__{qsafe}.css"
        else:
            fname = f"{slug}.css"
        return ("fonts.googleapis.com", fname)

    if host == "ajax.googleapis.com":
        rel = path_only.lstrip("/")
        if not rel:
            return (host, "index.html")
        return (host,) + tuple(rel.split("/"))

    rel = path_only.lstrip("/")
    if not rel:
        return prefix + ("index.html",)
    if path_only.endswith("/"):
        return prefix + tuple(rel.rstrip("/").split("/")) + ("index.html",)
    if path_needs_index(path_only):
        seg = rel.split("/") if rel else []
        return prefix + tuple(seg) + ("index.html",)
    return prefix + tuple(rel.split("/"))


def local_file_for_storage_key(storage_url: str) -> Path:
    return OUTPUT.joinpath(*url_to_local_rel_parts(storage_url))


def fetch(url: str) -> tuple[bytes, str | None]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=90) as resp:
        body = resp.read()
        ctype = resp.headers.get_content_type()
        return body, ctype


def iter_css_urls(css_text: str):
    for m in re.finditer(r"url\(\s*(['\"]?)([^'\"\)]+)\1\s*\)", css_text, re.I):
        yield m.group(2).strip()


def absolutize(raw: str, base_url: str) -> str | None:
    raw = raw.strip()
    if not raw or raw.startswith("#"):
        return None
    if raw.startswith(("mailto:", "tel:", "javascript:", "data:")):
        return None
    joined = urljoin(base_url, raw)
    p = urlparse(joined)
    if p.scheme not in ("http", "https"):
        return None
    host = p.netloc.lower()
    if p.scheme == "http":
        joined = urlunparse(("https", host, p.path, "", p.query, ""))
        p = urlparse(joined)
        host = p.netloc.lower()
    if host == "ajax.googleapis.com":
        return urlunparse(("https", host, p.path or "/", "", p.query, ""))
    if host in MIRROR_HOSTS or host.endswith(".editmysite.com"):
        return urlunparse(("https", host, p.path or "/", "", p.query, ""))
    return joined


def posix_relpath(from_file: Path, to_file: Path) -> str:
    rel = os.path.relpath(to_file, start=from_file.parent)
    return Path(rel).as_posix()


def resolve_target_storage_url(abs_u: str) -> str | None:
    p = urlparse(abs_u)
    host = p.netloc.lower()
    if host == "www.linguafrancainstitute.com":
        path = p.path or "/"
        ext = os.path.splitext(path)[1].lower()
        if ext in (".html", ".htm") or path_needs_index(path):
            return normalize_site_page_url(abs_u)
        return asset_canonical_key(abs_u)
    if host == "fonts.googleapis.com":
        return urlunparse(("https", host, p.path or "/", "", p.query, ""))
    if host == "ajax.googleapis.com":
        return asset_canonical_key(abs_u)
    if host in MIRROR_HOSTS or host.endswith(".editmysite.com"):
        return asset_canonical_key(abs_u)
    return None


def rewrite_url_attr(raw: str, page_url: str, page_file: Path) -> str:
    if skip_rewrite_url_raw(raw):
        return raw
    abs_u = absolutize(raw, page_url)
    if not abs_u:
        return raw
    tgt = resolve_target_storage_url(abs_u)
    if not tgt:
        return raw
    try:
        target_file = local_file_for_storage_key(tgt)
    except ValueError:
        return raw
    return posix_relpath(page_file, target_file)


def discover_urls_from_html(html: bytes, page_url: str) -> set[str]:
    soup = BeautifulSoup(html, "html.parser")
    found: set[str] = set()
    tags_attrs = [
        ("link", "href"),
        ("script", "src"),
        ("img", "src"),
        ("source", "src"),
        ("video", "src"),
        ("audio", "src"),
        ("iframe", "src"),
        ("a", "href"),
    ]
    for tag, attr in tags_attrs:
        for el in soup.find_all(tag):
            val = el.get(attr)
            if not val:
                continue
            u = absolutize(val, page_url)
            if u and is_mirrorable(u):
                found.add(u)

    for el in soup.find_all(True):
        srcset = el.get("srcset")
        if not srcset:
            continue
        for part in srcset.split(","):
            piece = part.strip().split()[0] if part.strip() else ""
            if piece:
                u = absolutize(piece, page_url)
                if u and is_mirrorable(u):
                    found.add(u)

    for el in soup.find_all("style"):
        if not el.string:
            continue
        for raw in iter_css_urls(el.string):
            u = absolutize(raw, page_url)
            if u and is_mirrorable(u):
                found.add(u)

    return found


def discover_urls_from_css(css_text: str, css_url: str) -> set[str]:
    found: set[str] = set()
    for raw in iter_css_urls(css_text):
        u = absolutize(raw, css_url)
        if u and is_mirrorable(u):
            found.add(u)
    return found


def rewrite_html(html: bytes, page_url: str, page_file: Path) -> bytes:
    soup = BeautifulSoup(html, "html.parser")
    tags_attrs = [
        ("link", "href"),
        ("script", "src"),
        ("img", "src"),
        ("source", "src"),
        ("video", "src"),
        ("audio", "src"),
        ("iframe", "src"),
        ("a", "href"),
    ]
    for tag, attr in tags_attrs:
        for el in soup.find_all(tag):
            val = el.get(attr)
            if not val:
                continue
            newv = rewrite_url_attr(val, page_url, page_file)
            if newv != val:
                el[attr] = newv

    for el in soup.find_all(True):
        srcset = el.get("srcset")
        if not srcset:
            continue
        parts_out = []
        for part in srcset.split(","):
            chunk = part.strip()
            if not chunk:
                continue
            bits = chunk.split()
            url_part = bits[0]
            rest = bits[1:]
            new_url = rewrite_url_attr(url_part, page_url, page_file)
            parts_out.append(" ".join([new_url] + rest))
        el["srcset"] = ", ".join(parts_out)

    for el in soup.find_all("style"):
        if el.string:
            el.string.replace_with(rewrite_css(el.string, page_url, page_file))

    for el in soup.select("a.__cf_email__[data-cfemail]"):
        hexv = el.get("data-cfemail") or ""
        try:
            email = decode_cf_email(hexv)
        except ValueError:
            continue
        el["href"] = f"mailto:{email}"
        el.clear()
        el.append(email)

    # Prefer minimal formatting changes while staying valid UTF-8 HTML
    out = soup.decode(formatter="minimal")
    return out.encode("utf-8")


def rewrite_css(css_text: str, css_url: str, css_file: Path) -> str:

    def repl(m):
        inner = m.group(2).strip()
        q = m.group(1) or ""
        abs_u = absolutize(inner, css_url)
        if not abs_u:
            return m.group(0)
        tgt = resolve_target_storage_url(abs_u)
        if not tgt:
            return m.group(0)
        try:
            target_file = local_file_for_storage_key(tgt)
        except ValueError:
            return m.group(0)
        rel = posix_relpath(css_file, target_file)
        return f"url({q}{rel}{q})"

    return re.sub(r"url\(\s*(['\"]?)([^'\"\)]+)\1\s*\)", repl, css_text, flags=re.I)


def extract_sitemap_urls() -> list[str]:
    xml_bytes, _ = fetch(SITEMAP_URL)
    root = ET.fromstring(xml_bytes)
    ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    urls: list[str] = []
    for loc in root.findall(".//sm:url/sm:loc", ns):
        if loc.text:
            urls.append(loc.text.strip())
    if SITE_ORIGIN + "/" not in urls and SITE_ORIGIN not in urls:
        urls.insert(0, SITE_ORIGIN + "/")
    return urls


def main() -> int:
    OUTPUT.mkdir(parents=True, exist_ok=True)

    seeds = extract_sitemap_urls()
    queue: list[str] = []
    queued: set[str] = set()

    def enqueue(u: str):
        if not u:
            return
        if skip_download_url(u):
            return
        if u.startswith("//"):
            u = "https:" + u
        pu = urlparse(u)
        if pu.scheme == "http":
            u = "https" + u[4:]
            pu = urlparse(u)
        if pu.scheme != "https":
            return
        if not is_mirrorable(u):
            return
        sk = storage_key(u)
        if sk in queued:
            return
        queued.add(sk)
        queue.append(u)

    for s in seeds:
        enqueue(s)

    failures: list[str] = []
    i = 0
    while i < len(queue):
        url = queue[i]
        i += 1
        try:
            if skip_download_url(url):
                print("SKIP", url)
                continue
            sk = storage_key(url)
            out_file = local_file_for_storage_key(sk)
            out_file.parent.mkdir(parents=True, exist_ok=True)

            body, ctype = fetch(url)
            pu = urlparse(url)
            host = pu.netloc.lower()

            is_xml_rss = body.lstrip().startswith(b"<?xml") and b"<rss" in body[:800]
            is_html = (
                host == "www.linguafrancainstitute.com"
                and not is_xml_rss
                and (
                    (ctype or "").startswith("text/html")
                    or (
                        body.lstrip().startswith(b"<")
                        and b"<html" in body[:2000].lower()
                    )
                )
            )
            is_css = (ctype or "").startswith("text/css") or pu.path.endswith(".css")

            if is_html:
                base = normalize_site_page_url(url)
                for u in discover_urls_from_html(body, base):
                    enqueue(u)
                body = rewrite_html(body, base, out_file)

            elif is_css:
                css_base = urljoin(url, ".")
                try:
                    text = body.decode("utf-8")
                except UnicodeDecodeError:
                    text = body.decode("latin-1")
                for u in discover_urls_from_css(text, css_base):
                    enqueue(u)
                body = rewrite_css(text, css_base, out_file).encode("utf-8")

            out_file.write_bytes(body)
            print("OK", sk, "->", out_file.relative_to(OUTPUT))
            time.sleep(0.12)
        except (HTTPError, URLError, TimeoutError, ValueError, OSError) as e:
            failures.append(f"{url} :: {e}")
            print("FAIL", url, e)

        sys.stdout.flush()

    if failures:
        print("\n--- Failures ---", file=sys.stderr)
        for f in failures:
            print(f, file=sys.stderr)
        return min(len(failures), 255)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
