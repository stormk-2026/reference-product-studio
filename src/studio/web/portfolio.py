"""Public, curated content; never enumerate private tenant uploads for the portfolio."""

import json
from pathlib import Path

PROJECTS = json.loads(Path(__file__).with_suffix(".json").read_text())
PROFILE = json.loads(Path(__file__).with_name("profile.json").read_text())
PROJECT_BY_SLUG = {p["slug"]: p for p in PROJECTS}
RESUME_TRACKS = {
    key: json.loads(Path(__file__).with_name(f"resume_{key}.json").read_text())
    for key in ("ai", "mobile")
}
# Both resumes cover the catalogue. Only the featured projects and their order differ.
featured = {item["slug"]: item for track in RESUME_TRACKS.values() for item in track["projects"]}
for track in RESUME_TRACKS.values():
    primary = {item["slug"] for item in track["projects"]}
    track["related"] = [item for slug, item in featured.items() if slug not in primary]
    track["additional"] = [project for project in PROJECTS if project["slug"] not in featured]

PUBLIC_PAGES = {"/", "/projects", "/tools", "/about", "/resume", "/robots.txt", "/sitemap.xml"}
PUBLIC_PAGES.update("/projects/" + p["slug"] for p in PROJECTS)
PUBLIC_PAGES.update("/resume/" + key for key in RESUME_TRACKS)
SOCIALS = [
    {"name": "GitHub", "url": "https://github.com/stormk-2026", "icon": "github"},
    {"name": "X", "url": "https://x.com/CryptoStormG", "icon": "x"},
    {"name": "Telegram", "url": "https://t.me/StormG0", "icon": "telegram"},
    {"name": "微信", "contact": "wechat", "icon": "wechat"},
    {"name": "邮箱", "contact": "email", "icon": "mail"},
]
