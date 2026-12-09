"""Print the public Chinese resume tracks offline using Jinja2 and Playwright.

Install Jinja2, pypdf, Playwright and its Chromium browser in the build environment,
then run `python scripts/build_resume_zh.py`. Chromium must have a Chinese font.
For private application copies, pass `--private-dir DIR` outside any checkout
and supply the mobile number on standard input. Public builds need no number.
No application server, private configuration or external HTTP access is used.
"""

import argparse
import re
import sys
import unicodedata
from datetime import datetime
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from urllib.parse import unquote, urlsplit
from zoneinfo import ZoneInfo

from jinja2 import Environment, FileSystemLoader, select_autoescape
from playwright.sync_api import sync_playwright
from pypdf import PdfReader, PdfWriter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from studio.web.portfolio import (  # noqa: E402
    PROFILE,
    PROJECT_BY_SLUG,
    PROJECTS,
    RESUME_TRACKS,
    SOCIALS,
)

WEB = ROOT / "src/studio/web"
STATIC = WEB / "static"
SITE = "https://stormstudio.top"
PAGE_COUNT = 3
PRIVATE_FILENAMES = {
    "ai": "郭慧康-AI应用开发工程师-BOSS投递版.pdf",
    "mobile": "郭慧康-Android与Flutter移动端开发工程师-BOSS投递版.pdf",
}


def rendered_pages():
    template = Environment(
        loader=FileSystemLoader(WEB / "templates"), autoescape=select_autoescape()
    ).get_template("portfolio_resume_track.html")
    pages = {}
    for key, track in RESUME_TRACKS.items():
        path = f"/resume/{key}"
        pages[path] = template.render(
            request=SimpleNamespace(url=SimpleNamespace(path=path)),
            page="resume_track",
            title=track["title"] + " · 郭慧康",
            description=track["intro"],
            projects=PROJECTS,
            project_by_slug=PROJECT_BY_SLUG,
            profile=PROFILE,
            socials=SOCIALS,
            resume_tracks=RESUME_TRACKS,
            track_key=key,
            track=track,
            year=datetime.now(ZoneInfo("Asia/Shanghai")).year,
        )
    return pages


def write_searchable_pdf(data, path):
    # Chromium on macOS sometimes assigns a radical to a Chinese glyph in the
    # text layer. Change only the ToUnicode destination, preserving glyphs.
    simplified = {"⻆": "角", "⻓": "长", "⻚": "页"}

    def correct(match):
        character = chr(int(match[2], 16))
        if "\u2f00" <= character <= "\u2fd5":
            character = unicodedata.normalize("NFKC", character)
        elif character in simplified:
            character = simplified[character]
        else:
            return match[0]
        return match[1] + f"<{ord(character):04X}>".encode("ascii")

    writer = PdfWriter(clone_from=BytesIO(data))
    if len(writer.pages) != PAGE_COUNT:
        raise ValueError(f"{path.name}: expected {PAGE_COUNT} pages, got {len(writer.pages)}.")
    for page in writer.pages:
        for ref in page["/Resources"]["/Font"].values():
            cmap = ref.get_object().get("/ToUnicode")
            if cmap is None:
                continue
            stream = cmap.get_object()
            original = stream.get_data()
            corrected = re.sub(rb"(?m)^(<[0-9A-Fa-f]+>[ \t]+)<([0-9A-Fa-f]{4})>$", correct, original)
            if original != corrected:
                stream.set_data(corrected)
    writer.write(path)
    for page in PdfReader(path).pages:
        if re.search(r"[\u2e80-\u2fdf]", page.extract_text() or ""):
            raise ValueError("Unexpected Unicode radical in searchable resume text.")


def build(output, phone=None):
    documents = rendered_pages()
    with TemporaryDirectory(dir=output) as staging, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(color_scheme="light", service_workers="block")
        missing = []

        def serve(route):
            url = urlsplit(route.request.url)
            path = unquote(url.path)
            if url.scheme == "https" and url.netloc == "stormstudio.top":
                if path in documents:
                    route.fulfill(content_type="text/html; charset=utf-8", body=documents[path])
                    return
                if path.startswith("/static/"):
                    asset = (WEB / path.lstrip("/")).resolve()
                    if asset.is_relative_to(STATIC) and asset.is_file():
                        route.fulfill(path=asset)
                        return
            missing.append(route.request.url)
            route.abort()

        context.route("**/*", serve)
        page = context.new_page()
        page.emulate_media(media="print")
        for key in RESUME_TRACKS:
            page.goto(f"{SITE}/resume/{key}", wait_until="load")
            page.evaluate("document.fonts.ready")
            if page.locator(".track-sheet").count() != PAGE_COUNT or missing:
                raise RuntimeError(f"Invalid resume layout or missing resources for {key}: {missing}")
            if phone:
                page.locator(".track-contact").evaluate(
                    """(contact, number) => {
                        const link = document.createElement('a');
                        link.href = 'tel:+86' + number;
                        link.textContent = '手机 ' + number;
                        contact.append(link);
                    }""",
                    phone,
                )
            name = PRIVATE_FILENAMES[key] if phone else f"stormg-resume-{key}-zh.pdf"
            path = Path(staging) / name
            pdf = page.pdf(
                format="A4",
                print_background=True,
                prefer_css_page_size=True,
                display_header_footer=False,
            )
            write_searchable_pdf(pdf, path)
        browser.close()
        for path in Path(staging).glob("*.pdf"):
            if phone:
                path.chmod(0o600)
            path.replace(output / path.name)
            print(output / path.name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--private-dir", type=Path, help="Private output directory outside Git")
    directory = parser.parse_args().private_dir
    if directory is None:
        build(STATIC / "portfolio")
    else:
        directory = directory.expanduser().resolve()
        if directory.is_relative_to(ROOT) or any(
            (parent / ".git").exists() for parent in (directory, *directory.parents)
        ):
            parser.error("Private copies require an output directory outside any checkout.")
        if sys.stdin.isatty():
            parser.error("Supply the private mobile number on standard input, using a pipe.")
        number = sys.stdin.readline().strip()
        if not re.fullmatch(r"1[3-9][0-9]{9}", number):
            parser.error("Expected a mainland Chinese mobile number on standard input.")
        directory.mkdir(parents=True, mode=0o700, exist_ok=True)
        build(directory, number)
