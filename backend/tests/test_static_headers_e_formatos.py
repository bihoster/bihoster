"""/static sai com nosniff e CSP restritiva; uploads de marca aceitam GIF e WebP pelo conteudo."""

import pytest

from app.routers import settings as settings_router

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
GIF = b"GIF89a" + b"\x00" * 32
WEBP = b"RIFF\x00\x00\x00\x00WEBP" + b"\x00" * 32
SVG = b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>"


@pytest.fixture
def admin(client):
    client.post("/auth/register", json={"name": "Admin", "email": "admin@example.com", "password": "SenhaForte123"})
    token = client.post("/auth/login", json={"email": "admin@example.com", "password": "SenhaForte123"}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(autouse=True)
def pasta_isolada(tmp_path, monkeypatch):
    monkeypatch.setattr(settings_router, "UPLOAD_DIR", tmp_path / "uploads")
    (tmp_path / "uploads").mkdir()
    return tmp_path / "uploads"


@pytest.mark.parametrize(("nome", "conteudo", "tipo", "ext"), [("a.gif", GIF, "image/gif", ".gif"), ("a.webp", WEBP, "image/webp", ".webp"), ("a.png", PNG, "image/png", ".png")])
def test_formatos_aceitos_com_extensao_do_conteudo(client, admin, pasta_isolada, nome, conteudo, tipo, ext):
    resp = client.post("/settings/logo", files={"file": (nome, conteudo, tipo)}, headers=admin)
    assert resp.status_code == 200, resp.text
    assert [p.suffix for p in pasta_isolada.iterdir()] == [ext]


def test_gif_com_nome_de_svg_e_recusado(client, admin, pasta_isolada):
    assert client.post("/settings/logo", files={"file": ("a.svg", GIF, "image/gif")}, headers=admin).status_code == 400
    assert list(pasta_isolada.iterdir()) == []


def test_logo_de_email_nao_aceita_gif_nem_conteudo_falso(client, admin, pasta_isolada):
    resp = client.post("/settings/email/logo", files={"file": ("a.png", SVG, "image/png")}, headers=admin)
    assert resp.status_code == 400
    assert list(pasta_isolada.iterdir()) == []
    assert client.post("/settings/email/logo", files={"file": ("a.gif", GIF, "image/gif")}, headers=admin).status_code == 400


def test_static_sai_com_nosniff_e_csp(client):
    resp = client.get("/static/changelog/nao-existe.png")
    assert resp.headers["x-content-type-options"] == "nosniff"
    csp = resp.headers["content-security-policy"]
    assert "default-src 'none'" in csp and "sandbox" in csp and "script" not in csp.replace("default-src", "")


def test_rotas_da_api_nao_ganham_o_csp_de_static(client):
    assert "sandbox" not in client.get("/health").headers.get("content-security-policy", "")
