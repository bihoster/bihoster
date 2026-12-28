"""QA: limite de tentativas de login por IP atras de proxy (TRUST_PROXY_HEADERS).

Esperado depois da correcao do Dev Backend:
- TRUST_PROXY_HEADERS ligado: o limite vale por IP real do cliente (X-Forwarded-For), nao pelo IP do proxy.
  Pessoas em IPs diferentes nao dividem o mesmo balde.
- TRUST_PROXY_HEADERS desligado: X-Forwarded-For e ignorado; trocar o cabecalho nao burla o limite.
Hoje o limiter usa get_remote_address (IP do proxy): o caso "ligado" deve FALHAR."""

import itertools

import pytest

from app.core.config import settings

_seq = itertools.count()


def _login(client, ip=None):
    # e-mail novo a cada tentativa: so o limite por IP deve agir, nao o bloqueio de conta
    headers = {"X-Forwarded-For": ip} if ip else {}
    return client.post(
        "/auth/login", json={"email": f"x{next(_seq)}@example.com", "password": "SenhaErrada123"}, headers=headers
    )


def _ate_o_limite(client, ip=None, max_tentativas=15):
    """Quantas tentativas passam antes do primeiro 429."""
    for n in range(max_tentativas):
        if _login(client, ip).status_code == 429:
            return n
    return max_tentativas


class TestProxyConfiado:
    @pytest.fixture(autouse=True)
    def _liga(self, monkeypatch):
        monkeypatch.setattr(settings, "trust_proxy_headers", True)

    def test_ips_diferentes_nao_dividem_o_mesmo_limite(self, client):
        passou_a = _ate_o_limite(client, "203.0.113.10")
        assert passou_a == 10, "o IP A deve ser barrado na 11a tentativa (10/minuto)"
        # outro IP real, mesmo proxy: nao pode herdar o bloqueio do A
        assert _login(client, "203.0.113.11").status_code == 401

    def test_o_mesmo_ip_continua_limitado(self, client):
        assert _ate_o_limite(client, "203.0.113.20") == 10
        assert _login(client, "203.0.113.20").status_code == 429


class TestProxyNaoConfiado:
    @pytest.fixture(autouse=True)
    def _desliga(self, monkeypatch):
        monkeypatch.setattr(settings, "trust_proxy_headers", False)

    def test_trocar_x_forwarded_for_nao_burla_o_limite(self, client):
        barrado = False
        for n in range(15):
            if _login(client, f"198.51.100.{n}").status_code == 429:
                barrado = True
                break
        assert barrado, "cabecalho forjado nao pode dar um balde novo a cada tentativa"

    def test_sem_proxy_o_limite_e_por_ip_da_conexao(self, client):
        assert _ate_o_limite(client) == 10
