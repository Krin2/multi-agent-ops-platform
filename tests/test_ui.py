"""Interfaz web: estáticos servidos con cabeceras seguras, y traducciones completas."""

import json
import re
from pathlib import Path

import fakeredis
import httpx
import pytest

from conftest import make_settings
from ops_platform.api.app import STATIC_DIR, create_app
from ops_platform.infra import JobStore

I18N = STATIC_DIR / "i18n"
LANGUAGES_JS = (STATIC_DIR / "js" / "i18n.js").read_text(encoding="utf-8")


def catalog(code: str) -> dict:
    return json.loads((I18N / f"{code}.json").read_text(encoding="utf-8"))


def registered_languages() -> list[dict]:
    return re.findall(r'\{ code: "(\w+)", name: "([^"]+)", flag: "(\w+)" \}', LANGUAGES_JS)


@pytest.fixture
async def client():
    app = create_app(JobStore(fakeredis.FakeAsyncRedis(decode_responses=True)), make_settings())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c


def test_every_registered_language_has_a_complete_catalog_and_flag():
    languages = registered_languages()
    assert {code for code, _, _ in languages} >= {"es", "en"}
    reference = set(catalog("es"))
    for code, _, flag in languages:
        assert set(catalog(code)) == reference, f"{code}: claves distintas de es"
        assert (STATIC_DIR / "flags" / f"{flag}.svg").exists()
        assert all(catalog(code).values()), f"{code}: hay traducciones vacías"


def test_spanish_is_the_default_language():
    assert 'DEFAULT_LANGUAGE = "es"' in LANGUAGES_JS
    assert 'lang="es"' in (STATIC_DIR / "index.html").read_text(encoding="utf-8")


def test_every_translation_key_used_in_code_exists():
    keys = set(catalog("es"))
    used = set()
    for js in (STATIC_DIR / "js").rglob("*.js"):
        used |= set(re.findall(r'\bt\("([\w.]+)"', js.read_text(encoding="utf-8")))
        used |= set(re.findall(r'data-i18n(?:-\w+)?="([\w.]+)"', js.read_text(encoding="utf-8")))
    used |= set(
        re.findall(
            r'"((?:tasks|approvals|kb|login|nav)\.[\w.]+)"',
            "".join(p.read_text(encoding="utf-8") for p in (STATIC_DIR / "js").rglob("*.js")),
        )
    )
    assert used - keys == set(), f"claves sin traducir: {sorted(used - keys)}"


def test_ui_never_inserts_html_from_data():
    for js in (STATIC_DIR / "js").rglob("*.js"):
        text = js.read_text(encoding="utf-8")
        assert "innerHTML" not in text and "insertAdjacentHTML" not in text, js.name
        assert "eval(" not in text


async def test_ui_is_served_with_a_content_security_policy(client):
    page = await client.get("/ui/")
    assert page.status_code == 200 and "text/html" in page.headers["content-type"]
    csp = page.headers["content-security-policy"]
    assert "default-src 'self'" in csp and "frame-ancestors 'none'" in csp
    assert page.headers["x-content-type-options"] == "nosniff"
    assert "Ops Platform" in page.text


async def test_root_redirects_to_the_ui_and_assets_are_reachable(client):
    root = await client.get("/", follow_redirects=False)
    assert root.status_code in (302, 307) and root.headers["location"] == "/ui/"
    for path in ("/ui/js/app.js", "/ui/css/app.css", "/ui/i18n/es.json", "/ui/flags/gb.svg"):
        assert (await client.get(path)).status_code == 200, path


def test_index_has_no_inline_scripts_or_styles():
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    assert "<style" not in html and not re.search(r"<script(?![^>]*\bsrc=)", html)
    assert Path(STATIC_DIR / "favicon.svg").exists()
