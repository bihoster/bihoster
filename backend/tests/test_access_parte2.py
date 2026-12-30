"""Permissoes unificadas, parte 2: coleções e relatórios cobrados pelo item do catálogo.

A coleção só organiza: o acesso ao conteúdo vem do que foi dado no relatório, e mexer em coleções é da permissão global
"organizar". A prova principal é a matriz: quem tem só um item faz aquilo e mais nada. Corpo vazio nas chamadas de
propósito: se a pessoa passa pela permissão a rota responde diferente de 403, e se não passa responde 403."""

import pytest

from app.core.access_catalog import PRESETS
from app.models.report import Report
from tests.conftest import dar_na_colecao

PASSWORD = "SenhaForte123"

# (método, caminho, item exigido); {ws} vira o id da coleção e {rel} o do relatório.
# Itens que se dão no relatório. Apagar o relatório fica por último: depois disso ele não existe mais.
ROTAS_DE_RELATORIO = [
    ("put", "/workspaces/{ws}/reports/{rel}", "relatorio.editar"),
    ("post", "/workspaces/{ws}/reports/{rel}/thumbnail", "relatorio.miniatura"),
    ("get", "/workspaces/{ws}/reports/{rel}/thumbnail/jobs/x", "relatorio.miniatura"),
    ("delete", "/workspaces/{ws}/reports/{rel}/thumbnail", "relatorio.miniatura"),
    ("post", "/workspaces/{ws}/powerbi/reports/{rel}/refresh", "powerbi.atualizar"),
    ("post", "/workspaces/{ws}/powerbi/reports/{rel}/export-email", "relatorio.exportar"),
    ("post", "/workspaces/{ws}/powerbi/reports/{rel}/export-download", "relatorio.exportar"),
    ("delete", "/workspaces/{ws}/reports/{rel}", "relatorio.excluir"),
]
# Rotas da coleção: só as permissões globais abrem. Apagar a coleção é testado à parte.
ROTAS_DE_COLECAO = [
    ("post", "/workspaces/{ws}/reports/", "colecao.organizar"),
    ("post", "/workspaces/{ws}/reports/{rel}/move", "colecao.organizar"),
    ("put", "/workspaces/{ws}", "colecao.organizar"),
    ("get", "/workspaces/{ws}/audit/", "auditoria.ver"),
]
ROTAS = ROTAS_DE_COLECAO + ROTAS_DE_RELATORIO
CHAVES_DE_RELATORIO = sorted({chave for _, _, chave in ROTAS_DE_RELATORIO})


def _entrar(client, email):
    client.post("/auth/register", json={"name": email.split("@")[0], "email": email, "password": PASSWORD})
    token = client.post("/auth/login", json={"email": email, "password": PASSWORD}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _id_da_pessoa(client, admin, email):
    return next(u["id"] for u in client.get("/users/", headers=admin).json() if u["email"] == email)


def _relatorio(db, ws, nome="Painel"):
    report = Report(collection_id=ws, name=nome, pbi_workspace_id="ws", pbi_report_id=nome)
    db.add(report)
    db.commit()
    return report.id


@pytest.fixture
def cenario(client, db_session):
    admin = _entrar(client, "admin@example.com")
    pessoa = _entrar(client, "pessoa@example.com")
    ws = client.post("/workspaces/", json={"name": "Vendas"}, headers=admin).json()["id"]
    return {
        "admin": admin,
        "pessoa": pessoa,
        "pessoa_id": _id_da_pessoa(client, admin, "pessoa@example.com"),
        "ws": ws,
        "rel": _relatorio(db_session, ws),
    }


def _dar_global(client, c, chaves):
    resp = client.put(
        f"/access/users/{c['pessoa_id']}", json={"blocks": [{"workspace_id": None, "permissions": chaves}]}, headers=c["admin"]
    )
    assert resp.status_code == 200, resp.text


def _dar(client, c, chaves, rel=None):
    resp = client.put(
        f"/access-panel/report/{rel or c['rel']}/user/{c['pessoa_id']}", json={"permissions": chaves}, headers=c["admin"]
    )
    assert resp.status_code == 200, resp.text


def _grupo(client, c):
    grupo = client.post("/groups/", json={"name": "Time"}, headers=c["admin"]).json()["id"]
    client.post(f"/groups/{grupo}/members", json={"email": "pessoa@example.com"}, headers=c["admin"])
    return grupo


def _chamar(client, c, metodo, caminho, quem="pessoa"):
    return client.request(metodo.upper(), caminho.format(ws=c["ws"], rel=c["rel"]), json={}, headers=c[quem])


class TestSemPermissao:
    @pytest.mark.parametrize("metodo,caminho,chave", ROTAS)
    def test_quem_so_ve_o_relatorio_recebe_403(self, client, cenario, metodo, caminho, chave):
        # Ver o relatório não dá nenhuma das ações
        _dar(client, cenario, ["relatorio.ver"])
        assert _chamar(client, cenario, metodo, caminho).status_code == 403

    @pytest.mark.parametrize("metodo,caminho,chave", ROTAS)
    def test_administrador_da_plataforma_passa_em_todas(self, client, cenario, metodo, caminho, chave):
        assert _chamar(client, cenario, metodo, caminho, quem="admin").status_code != 403


class TestCadaItemFazSoOQueDiz:
    @pytest.mark.parametrize("chave", CHAVES_DE_RELATORIO)
    def test_um_item_no_relatorio_libera_so_as_rotas_dele(self, client, cenario, chave):
        _dar(client, cenario, [chave])

        for metodo, caminho, exigida in ROTAS:
            status = _chamar(client, cenario, metodo, caminho).status_code
            if exigida == chave:
                assert status != 403, (metodo, caminho)
            else:
                assert status == 403, (metodo, caminho, chave)

    @pytest.mark.parametrize("chave", ["colecao.organizar", "auditoria.ver"])
    def test_permissao_global_abre_as_rotas_de_colecao_e_nao_o_conteudo(self, client, cenario, chave):
        _dar_global(client, cenario, [chave])

        for metodo, caminho, exigida in ROTAS:
            status = _chamar(client, cenario, metodo, caminho).status_code
            if exigida == chave:
                assert status != 403, (metodo, caminho)
            else:
                assert status == 403, (metodo, caminho, chave)

    def test_item_dado_em_relatorio_de_outra_colecao_nao_vale_aqui(self, client, cenario, db_session):
        outra = client.post("/workspaces/", json={"name": "Outra"}, headers=cenario["admin"]).json()["id"]
        de_la = _relatorio(db_session, outra, "De la")
        _dar(client, cenario, ["relatorio.editar"], rel=de_la)

        assert _chamar(client, cenario, "put", "/workspaces/{ws}/reports/{rel}").status_code == 403
        assert client.put(f"/workspaces/{outra}/reports/{de_la}", json={}, headers=cenario["pessoa"]).status_code != 403

    def test_permissao_que_vem_de_grupo_vale_igual(self, client, cenario):
        grupo = _grupo(client, cenario)
        resp = client.put(
            f"/access-panel/report/{cenario['rel']}/group/{grupo}",
            json={"permissions": ["relatorio.excluir"]},
            headers=cenario["admin"],
        )
        assert resp.status_code == 200, resp.text

        assert _chamar(client, cenario, "put", "/workspaces/{ws}/reports/{rel}").status_code == 403
        assert _chamar(client, cenario, "delete", "/workspaces/{ws}/reports/{rel}").status_code != 403

    def test_organizar_permite_excluir_a_colecao(self, client, cenario):
        assert client.delete(f"/workspaces/{cenario['ws']}", headers=cenario["pessoa"]).status_code == 403
        _dar_global(client, cenario, ["colecao.organizar"])
        assert client.delete(f"/workspaces/{cenario['ws']}", headers=cenario["pessoa"]).status_code == 204


class TestQuemJaEraEditorOuAdministradorContinuaIgual:
    """O que cada papel antigo fazia num relatório continua valendo depois da conversão. O que era da coleção em si
    (publicar, reordenar, renomear, excluir, auditoria) não é copiado."""

    def _grupo_com(self, client, c, db, chaves):
        dar_na_colecao(db, c["ws"], chaves, group_id=_grupo(client, c))

    def _conferir(self, client, c, livres):
        for metodo, caminho, exigida in ROTAS:
            status = _chamar(client, c, metodo, caminho).status_code
            assert (status != 403) == (exigida in livres), (metodo, caminho)

    def test_editor_continua_editando_o_relatorio_e_nao_exporta(self, client, cenario, db_session):
        self._grupo_com(client, cenario, db_session, list(PRESETS["editor"]))
        self._conferir(client, cenario, {"relatorio.editar", "relatorio.miniatura", "powerbi.atualizar", "relatorio.excluir"})

    def test_administrador_da_colecao_fica_com_o_do_relatorio_e_nao_exporta(self, client, cenario, db_session):
        self._grupo_com(client, cenario, db_session, list(PRESETS["administrador"]))
        # Exportar por e-mail era só do administrador da plataforma e continua assim, até alguém ligar o item
        self._conferir(client, cenario, {"relatorio.editar", "relatorio.miniatura", "powerbi.atualizar", "relatorio.excluir"})


class TestRotasGlobaisDeColecao:
    def test_ver_todas_as_colecoes(self, client, cenario):
        assert client.get("/workspaces/all", headers=cenario["pessoa"]).status_code == 403
        _dar_global(client, cenario, ["colecao.organizar"])
        resp = client.get("/workspaces/all", headers=cenario["pessoa"])
        assert resp.status_code == 200 and [w["name"] for w in resp.json()] == ["Vendas"]

    def test_criar_colecao_exige_organizar_e_nao_da_acesso_a_relatorio(self, client, cenario):
        assert client.post("/workspaces/", json={"name": "Nova"}, headers=cenario["pessoa"]).status_code == 403

        _dar_global(client, cenario, ["colecao.organizar"])
        resp = client.post("/workspaces/", json={"name": "Nova"}, headers=cenario["pessoa"])
        assert resp.status_code == 201
        nova = resp.json()["id"]

        # Organizar vale em qualquer coleção, a criada e as outras
        assert client.put(f"/workspaces/{nova}", json={"name": "Nova 2"}, headers=cenario["pessoa"]).status_code == 200
        assert client.put(f"/workspaces/{cenario['ws']}", json={"name": "X"}, headers=cenario["pessoa"]).status_code == 200
        # Mas não abre nem lista o conteúdo
        lista = client.get(f"/workspaces/{cenario['ws']}/reports/", headers=cenario["pessoa"])
        assert lista.status_code == 200 and lista.json() == []
        assert _chamar(client, cenario, "get", "/workspaces/{ws}/reports/{rel}").status_code == 403

    def test_criar_colecao_pelo_administrador_nao_cria_permissao_avulsa_para_ele(self, client, cenario, db_session):
        from app.models.access_grant import AccessGrant

        client.post("/workspaces/", json={"name": "Nova"}, headers=cenario["admin"])
        assert db_session.query(AccessGrant).filter(AccessGrant.user_id.isnot(None)).count() == 0


class TestCatalogoDoPowerBi:
    CAMINHO = "/powerbi/connections/1/workspaces"

    def test_leitor_nao_lista_o_power_bi(self, client, cenario):
        _dar(client, cenario, ["relatorio.ver"])
        assert client.get(self.CAMINHO, headers=cenario["pessoa"]).status_code == 403

    def test_quem_organiza_publica_e_por_isso_lista(self, client, cenario):
        _dar_global(client, cenario, ["colecao.organizar"])
        assert client.get(self.CAMINHO, headers=cenario["pessoa"]).status_code != 403

    def test_quem_edita_algum_relatorio_lista(self, client, cenario):
        # O formulário de editar o relatório usa esta lista
        _dar(client, cenario, ["relatorio.editar"])
        assert client.get(self.CAMINHO, headers=cenario["pessoa"]).status_code != 403

    def test_outras_permissoes_de_relatorio_nao_bastam(self, client, cenario):
        _dar(client, cenario, ["relatorio.excluir", "assinatura.criar"])
        assert client.get(self.CAMINHO, headers=cenario["pessoa"]).status_code == 403
