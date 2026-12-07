import re
from datetime import date
from xml.etree import ElementTree

from fastapi.testclient import TestClient

from studio.web.app import create_app
from studio.web.portfolio import PROJECTS, PUBLIC_PAGES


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
                    if path == "/resume":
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


def test_home_timeline_links_to_dated_public_projects(tmp_path):
    with TestClient(create_app(tmp_path), base_url="http://localhost") as client:
        home = client.get("/").text
        section = re.search(r'<section\b[^>]* id="timeline"[^>]*>(.*?)</section>', home, re.S)
        assert section, "Home page must expose the timeline anchor"
        listing = re.search(r'<ol class="milestone-list">.*?</ol>', section[1], re.S)
        assert listing, "Milestones must be available in the server-rendered page"
        items = ElementTree.fromstring(listing[0]).findall("li")
        assert len(items) >= 2
        dates = []
        for item in items:
            month = item.find(".//time").attrib["datetime"]
            dates.append(date.fromisoformat(month + "-01"))
            links = item.findall(".//a")
            assert links, f"Milestone {month} needs a detail link"
            for link in links:
                target = link.attrib["href"]
                if target == "/about#experience":
                    assert 'id="experience"' in client.get("/about").text
                else:
                    assert target.startswith("/projects/") and target in PUBLIC_PAGES
        assert dates == sorted(dates, reverse=True)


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
