import re
from datetime import date
from xml.etree import ElementTree

from fastapi.testclient import TestClient

from studio.web.app import create_app
from studio.web.portfolio import PROJECTS, PUBLIC_PAGES, RESUME_TRACKS


def test_public_portfolio_does_not_create_private_workflow(tmp_path, monkeypatch):
    app = create_app(tmp_path, auth_enabled=True, registration_enabled=False)
    user = app.state.accounts.create("studio", "offline-password-only", owner=True)
    token = app.state.accounts.issue(user)

    def private_workflow_forbidden(*args):
        raise AssertionError("Public browsing must not load private tenant data")

    monkeypatch.setattr(app.state.tenants, "workflow", private_workflow_forbidden)
    with TestClient(app, base_url="https://stormstudio.top") as client:
        for authenticated in (False, True):
            if authenticated:
                client.cookies.set("studio_session", token)
            for path in PUBLIC_PAGES:
                response = client.get(path)
                assert response.status_code == 200, path
                if response.headers["content-type"].startswith("text/html"):
                    assert "Storm Studio" in response.text
                    assert "浙ICP备2026082439号-1" in response.text
                    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
                    if path == "/resume" or path.startswith("/resume/"):
                        assert "<h1>郭慧康</h1>" in response.text
                    else:
                        assert "stormg" in response.text, path
                        assert "郭慧康" not in response.text, path
                        assert "huikang guo" not in response.text.casefold(), path
            assert client.get("/projects/unknown").status_code == 404
            legacy_tools = client.get("/tools", follow_redirects=False)
            assert legacy_tools.status_code == 308
            assert legacy_tools.headers["location"] == "/projects/visual-workbench"
    assert not (tmp_path / "studio.db").exists()


def test_role_resumes_cover_the_same_catalogue_with_distinct_priorities(tmp_path):
    app = create_app(tmp_path, auth_enabled=True)
    with TestClient(app, base_url="https://stormstudio.top") as client:
        hub = client.get("/resume").text
        assert 'href="/static/portfolio/stormg-resume-en.pdf?' in hub
        downloads = []
        selections = []
        for key, track in RESUME_TRACKS.items():
            path = "/resume/" + key
            page = client.get(path)
            assert page.status_code == 200
            assert f'href="{path}"' in hub and track["title"] in page.text
            assert not re.search(r"(?<!\d)1[3-9]\d{9}(?!\d)", page.text)
            selected = re.findall(r'data-resume-project="([^"]+)"', page.text)
            expected = {project["slug"] for project in PROJECTS}
            assert len(selected) == len(expected) and set(selected) == expected
            featured = [item["slug"] for item in track["projects"]]
            assert selected[: len(featured)] == featured
            assert page.text.count('class="track-sheet"') == 3
            for skill in ("Android", "Flutter", "Python", "FastAPI", "ComfyUI", "AI Coding"):
                assert skill in page.text
            selections.append(selected)
            for slug in selected:
                assert f'href="https://stormstudio.top/projects/{slug}"' in page.text
            link = re.search(r'href="(/static/portfolio/[^"]+\.pdf\?[^"]+)" download=', page.text)
            assert link and link[1] in hub and f"-{key}-zh.pdf" in link[1]
            pdf = client.get(link[1])
            assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf"
            assert pdf.content.startswith(b"%PDF-")
            downloads.append(pdf.content)
        assert selections[0] != selections[1] and downloads[0] != downloads[1]
        assert client.get("/resume/unknown").status_code == 404


def test_home_timeline_links_to_dated_public_projects(tmp_path):
    with TestClient(create_app(tmp_path), base_url="http://localhost") as client:
        home = client.get("/").text
        section = re.search(r'<section\b[^>]* id="timeline"[^>]*>(.*?)</section>', home, re.S)
        assert section, "Home page must expose the timeline anchor"
        timeline = ElementTree.fromstring(section[0])
        items = timeline.findall(".//ol[@class='milestone-list']/li")
        projects = {"/projects/" + project["slug"]: project["name"] for project in PROJECTS}
        linked_projects = set()
        year_targets = {}
        dates = []
        about = client.get("/about").text
        for item in items:
            month = item.find(".//time").attrib["datetime"]
            when = date.fromisoformat(month + "-01")
            dates.append(when)
            target_id = f"timeline-{when.year}"
            if when.year not in year_targets:
                assert item.get("id") == target_id
                year_targets[when.year] = "#" + target_id
            else:
                assert item.get("id") != target_id
            links = item.findall(".//a")
            assert links, f"Milestone {month} needs a detail link"
            for link in links:
                target = link.attrib["href"]
                path, _, fragment = target.partition("#")
                if path == "/about":
                    assert fragment and f'id="{fragment}"' in about
                else:
                    assert target in projects
                    detail = client.get(target, follow_redirects=False)
                    assert detail.status_code == 200
                    assert projects[target] in detail.text
                    linked_projects.add(target)
        assert linked_projects == set(projects)
        assert dates == sorted(dates, reverse=True)
        nav = timeline.find(".//nav[@aria-label='按年份浏览作品时间线']")
        assert nav is not None
        jumps = nav.findall(".//a")
        assert [link.get("href") for link in jumps] == list(year_targets.values())
        for year, link in zip(year_targets, jumps, strict=True):
            assert str(year) in "".join(link.itertext())


def test_workspace_requires_login_and_preserves_only_allowed_tool(tmp_path):
    app = create_app(tmp_path, auth_enabled=True, registration_enabled=False)
    with TestClient(app, base_url="https://stormstudio.top", follow_redirects=False) as client:
        for tool in ("promo", "drawing", "content"):
            response = client.get("/studio?tool=" + tool)
            assert response.status_code == 303
            assert response.headers["location"] == "/login?tool=" + tool
        assert client.get("/studio?tool=https://evil.example").headers["location"] == "/login"
        for path in (
            "/api/state",
            "/api/account",
            "/api/assets/private",
            "/api/jobs/private/export",
        ):
            assert client.get(path).status_code == 401
        user = app.state.accounts.create("studio", "offline-password-only", owner=True)
        client.cookies.set("studio_session", app.state.accounts.issue(user))
        assert client.get("/login?tool=content").headers["location"] == "/studio?tool=content"
        assert client.get("/studio?tool=content").status_code == 200
        assert client.get("/api/account").json()["quota"]["limit"] is None


def test_public_media_range_and_upcoming_release_links(tmp_path):
    with TestClient(create_app(tmp_path, auth_enabled=True), base_url="http://localhost") as client:
        for project in PROJECTS:
            for filename, _ in project["images"]:
                response = client.get("/static/portfolio/" + filename)
                assert response.status_code == 200
                assert response.headers["content-type"].startswith("image/")
                assert response.headers["cache-control"] == "public, max-age=86400"
        video = client.get("/static/portfolio/flow-demo.mp4", headers={"Range": "bytes=0-1023"})
        assert video.status_code == 206
        assert len(video.content) == 1024
        assert video.headers["content-type"] == "video/mp4"
        for slug in ("seek",):
            page = client.get("/projects/" + slug).text
            assert "上架中" in page
            assert '.apk"' not in page
        flow_page = client.get("/projects/flow").text
        assert "Google Play 已上架" in flow_page
        assert "https://play.google.com/store/apps/details?id=com.stormg.flower" in flow_page
        assert "正在准备上架" not in flow_page
        assert 'preload="none"' in flow_page
        sitemap = client.get("/sitemap.xml").text
        assert "/studio<" not in sitemap
        assert "/api/" not in sitemap
        assert "/tools<" not in sitemap
