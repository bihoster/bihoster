"""Limite de taxa atras do nginx: com TRUST_PROXY_HEADERS=true cada IP real tem o seu balde; sem isso o header e ignorado
(ninguem escapa do limite forjando o X-Forwarded-For)."""

from starlette.requests import Request

from app.core.config import settings
from app.core.rate_limit import client_key


def _request(forwarded: str | None, peer: str = "172.18.0.5") -> Request:
    headers = [(b"x-forwarded-for", forwarded.encode())] if forwarded is not None else []
    return Request({"type": "http", "headers": headers, "client": (peer, 1234), "method": "GET", "path": "/"})


def _login(client, email: str, forwarded: str | None = None):
    headers = {"x-forwarded-for": forwarded} if forwarded else {}
    return client.post("/auth/login", json={"email": email, "password": "errada"}, headers=headers)


def test_sem_trust_proxy_usa_o_ip_da_conexao_e_ignora_o_header(monkeypatch):
    monkeypatch.setattr(settings, "trust_proxy_headers", False)
    assert client_key(_request("203.0.113.9")) == "172.18.0.5"


def test_com_trust_proxy_usa_a_entrada_que_o_proxy_acrescentou(monkeypatch):
    monkeypatch.setattr(settings, "trust_proxy_headers", True)
    monkeypatch.setattr(settings, "trusted_proxy_hops", 1)
    assert client_key(_request("203.0.113.9")) == "203.0.113.9"
    # entradas forjadas pelo cliente vem antes; a do proxy e a ultima
    assert client_key(_request("1.1.1.1, 2.2.2.2, 203.0.113.9")) == "203.0.113.9"


def test_com_dois_proxies_confiaveis_pula_o_ultimo(monkeypatch):
    monkeypatch.setattr(settings, "trust_proxy_headers", True)
    monkeypatch.setattr(settings, "trusted_proxy_hops", 2)
    assert client_key(_request("9.9.9.9, 203.0.113.9, 172.18.0.2")) == "203.0.113.9"


def test_com_trust_proxy_sem_header_cai_no_ip_da_conexao(monkeypatch):
    monkeypatch.setattr(settings, "trust_proxy_headers", True)
    monkeypatch.setattr(settings, "trusted_proxy_hops", 1)
    assert client_key(_request(None)) == "172.18.0.5"
    monkeypatch.setattr(settings, "trusted_proxy_hops", 3)
    assert client_key(_request("203.0.113.9")) == "172.18.0.5"


def test_forwarded_client_ip_ignora_o_que_o_cliente_escreveu():
    from app.core.rate_limit import forwarded_client_ip

    assert forwarded_client_ip("6.6.6.6, 203.0.113.7") == "203.0.113.7"
    assert forwarded_client_ip("6.6.6.6, 203.0.113.7", hops=2) == "6.6.6.6"
    assert forwarded_client_ip("203.0.113.7", hops=2) is None
    assert forwarded_client_ip("") is None


def test_login_atras_do_proxy_um_ip_estourar_nao_trava_os_outros(client, monkeypatch):
    monkeypatch.setattr(settings, "trust_proxy_headers", True)
    monkeypatch.setattr(settings, "trusted_proxy_hops", 1)
    codigos = [_login(client, f"x{i}@teste.com", "203.0.113.1").status_code for i in range(11)]
    assert codigos[:10] == [401] * 10
    assert codigos[10] == 429
    assert _login(client, "y@teste.com", "203.0.113.2").status_code == 401


def test_login_sem_trust_proxy_forjar_o_header_nao_foge_do_limite(client, monkeypatch):
    monkeypatch.setattr(settings, "trust_proxy_headers", False)
    codigos = [_login(client, f"x{i}@teste.com", f"198.51.100.{i}").status_code for i in range(11)]
    assert codigos[10] == 429


def test_trava_por_conta_continua_valendo_atras_do_proxy(client, db_session, make_user, monkeypatch):
    monkeypatch.setattr(settings, "trust_proxy_headers", True)
    monkeypatch.setattr(settings, "trusted_proxy_hops", 1)
    from app.core.security import hash_password

    make_user("alvo@teste.com").hashed_password = hash_password("SenhaCerta123")
    db_session.commit()
    # ips diferentes (cada um com o seu balde) erram a senha da mesma conta ate travar
    for i in range(settings.max_failed_login_attempts):
        assert _login(client, "alvo@teste.com", f"203.0.113.{10 + i}").status_code == 401
    assert _login(client, "alvo@teste.com", "203.0.113.99").status_code == 423
