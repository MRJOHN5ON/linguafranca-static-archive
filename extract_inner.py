from pathlib import Path
from bs4 import BeautifulSoup

SITE = Path(__file__).parent / "site"
pages = [
    "index.html",
    "services.html",
    "language-classes.html",
    "written-translation.html",
    "spoken-interpreting.html",
    "study-abroad-programs.html",
    "song-writing--lyrical-composition.html",
    "trade--interchange.html",
    "about.html",
    "teachers--coaches.html",
    "methods--materials.html",
    "pedagogy--philosophy.html",
    "reviews--testimonials.html",
    "contact.html",
    "blog.html",
]

for p in pages:
    path = SITE / p
    if not path.exists():
        print("MISSING", p)
        continue
    html = path.read_text(encoding="utf-8", errors="replace")
    soup = BeautifulSoup(html, "html.parser")
    main = soup.select_one("#wsite-content")
    if not main:
        print("NO MAIN", p)
        continue
    print("===", p, "===")
    print(main.get_text("\n", strip=True))
    print()

post_path = SITE / "blog" / "so-i-finally-did-it" / "index.html"
if post_path.exists():
    html = post_path.read_text(encoding="utf-8", errors="replace")
    soup = BeautifulSoup(html, "html.parser")
    main = soup.select_one("#wsite-content") or soup.select_one(".blog-content")
    print("=== blog post ===")
    if main:
        print(main.get_text("\n", strip=True)[:8000])
    else:
        print(soup.get_text("\n", strip=True)[:4000])
