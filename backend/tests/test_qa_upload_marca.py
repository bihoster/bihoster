"""QA: upload de marca (/settings/logo, /favicon, /login-image, /tv-panel-background).

Esperado: o servidor decide pelo CONTEUDO e pela extensao, nao pelo Content-Type enviado pelo cliente.
.html/.svg com Content-Type forjado image/png deve ser recusado (4xx) e nada ser gravado; PNG/JPEG de verdade
continuam aceitos, e a extensao gravada nao pode ser .html/.svg. Hoje so o Content-Type e conferido: os casos
forjados devem FALHAR."""

import pytest

from app.routers import settings as settings_router

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 32
SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
HTML = b"<html><script>alert(document.domain)</script></html>"
ROTAS = ["/settings/logo", "/settings/favicon", "/settings/login-image", "/settings/tv-panel-background"]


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


def _enviar(client, admin, rota, nome, conteudo, tipo):
    return client.post(rota, files={"file": (nome, conteudo, tipo)}, headers=admin)


@pytest.mark.parametrize("rota", ROTAS)
@pytest.mark.parametrize(
    ("nome", "conteudo"),
    [("x.html", HTML), ("x.svg", SVG), ("x.svg", PNG), ("x.html", PNG), ("x.png", SVG), ("x.png", HTML), ("x.htm", HTML), ("x.xhtml", HTML)],
)
def test_arquivo_perigoso_com_content_type_forjado_e_recusado(client, admin, pasta_isolada, rota, nome, conteudo):
    resp = _enviar(client, admin, rota, nome, conteudo, "image/png")
    assert 400 <= resp.status_code < 500, f"{nome} aceito: {resp.status_code} {resp.text[:120]}"
    assert list(pasta_isolada.iterdir()) == [], "nada pode ir para o disco"


@pytest.mark.parametrize("rota", ROTAS)
def test_svg_declarado_como_svg_continua_recusado(client, admin, rota):
    assert _enviar(client, admin, rota, "x.svg", SVG, "image/svg+xml").status_code == 400


@pytest.mark.parametrize("rota", ROTAS)
@pytest.mark.parametrize(("nome", "conteudo", "tipo"), [("logo.png", PNG, "image/png"), ("foto.jpg", JPEG, "image/jpeg")])
def test_imagem_de_verdade_continua_aceita(client, admin, pasta_isolada, rota, nome, conteudo, tipo):
    resp = _enviar(client, admin, rota, nome, conteudo, tipo)
    assert resp.status_code == 200, resp.text
    assert len(list(pasta_isolada.iterdir())) == 1


def test_png_de_verdade_com_nome_perigoso_nao_vira_html(client, admin, pasta_isolada):
    resp = _enviar(client, admin, "/settings/logo", "evil.html", PNG, "image/png")
    if resp.status_code == 200:  # aceitar so e valido se a extensao gravada for de imagem
        url = resp.json()["logo_url"]
        assert url.rsplit(".", 1)[-1].lower() in {"png", "jpg", "jpeg", "ico"}
    else:
        assert 400 <= resp.status_code < 500


def test_sem_permissao_nao_envia(client, admin):
    client.post("/auth/register", json={"name": "B", "email": "b@example.com", "password": "SenhaForte123"})
    tk = client.post("/auth/login", json={"email": "b@example.com", "password": "SenhaForte123"}).json()["access_token"]
    resp = _enviar(client, {"Authorization": f"Bearer {tk}"}, "/settings/logo", "x.png", PNG, "image/png")
    assert resp.status_code == 403
