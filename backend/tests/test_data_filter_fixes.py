"""Filtro de dados (customData): grupo que amplia o filtro, miniatura antiga e itens de TV de antes do filtro. Dados ficticios."""

from unittest.mock import patch

import pytest
from fastapi import HTTPException

from app.core import audit_revert, catalog_sync, data_filter, tv_images
from app.models.access_grant import AccessGrant
from app.models.catalog_sync import DatasetRoleGrant
from app.models.dataset_grant import DatasetGrant
from app.models.invite import GroupInvite
from app.models.report import Report
from app.models.workspace import GroupMember
from tests.test_data_filter import _completo, _ligar, _v
from tests.test_data_filter_outputs import _preparar, _tv
from tests.test_dataset_security import cena  # noqa: F401  (cena e fixture)


def _delegar(db_session, pessoa):
    for chave in ("grupos.participantes", "membros.adicionar"):
        db_session.add(AccessGrant(user_id=pessoa.id, permission_key=chave))
    db_session.commit()


class TestEntrarEmGrupoNaoAmpliaDados:
    @pytest.fixture(params=["valores", "funcao"])
    def diretoria(self, request, client, db_session, cena):
        """O grupo regional so carrega acesso a dados do ds-1: valores do filtro ou uma funcao de RLS."""
        if request.param == "valores":
            assert _ligar(client, cena, [_v(cena["regional"], "empresa", grupo=True)]).status_code == 200
        else:
            db_session.add(DatasetRoleGrant(dataset_id=cena["ds1"].id, group_id=cena["regional"].id, pbi_role="Tudo"))
            db_session.commit()
        _delegar(db_session, cena["ana_u"])
        return cena["regional"]

    @pytest.mark.parametrize("rota,email", [
        ("members", "ana@example.com"), ("members", "beto@example.com"),
        ("invite", "ana@example.com"), ("invite", "beto@example.com"), ("invite", "novo@example.com"),
    ])
    def test_sem_modelo_seguranca_nao_coloca_ninguem(self, client, db_session, cena, diretoria, rota, email):
        resposta = client.post(f"/groups/{diretoria.id}/{rota}", json={"email": email}, headers=cena["ana"])

        assert resposta.status_code == 403
        assert db_session.query(GroupMember).filter_by(group_id=diretoria.id).count() == 0
        assert db_session.query(GroupInvite).filter_by(group_id=diretoria.id).count() == 0

    @pytest.mark.parametrize("rota,status", [("members", 201), ("invite", 200)])
    def test_quem_configura_a_seguranca_do_modelo_coloca(self, client, db_session, cena, diretoria, rota, status):
        db_session.add(DatasetGrant(dataset_id=cena["ds1"].id, user_id=cena["ana_u"].id, permission_key="modelo.seguranca"))
        db_session.commit()

        resposta = client.post(f"/groups/{diretoria.id}/{rota}", json={"email": "beto@example.com"}, headers=cena["ana"])

        assert resposta.status_code == status, resposta.text


@pytest.fixture
def miniaturas(tmp_path, monkeypatch):
    monkeypatch.setattr(data_filter, "THUMBNAIL_DIR", tmp_path)
    return tmp_path


def _com_miniatura(db_session, pasta, relatorio_id, nome="antiga.png"):
    (pasta / nome).write_bytes(b"png")
    relatorio = db_session.get(Report, relatorio_id)
    relatorio.thumbnail_url = f"/static/uploads/{nome}"
    db_session.commit()
    return relatorio


class TestMiniaturaAntiga:
    def test_ligar_o_filtro_apaga_o_arquivo_e_o_endereco_so_do_modelo(self, client, db_session, cena, miniaturas):
        do_modelo = _com_miniatura(db_session, miniaturas, cena["rel1"]["id"])
        outro = _com_miniatura(db_session, miniaturas, cena["rel2"]["id"], "outra.png")

        resposta = _ligar(client, cena, _completo(cena))

        assert resposta.status_code == 200 and resposta.json()["thumbnails_removed"] == 1
        db_session.refresh(do_modelo)
        db_session.refresh(outro)
        assert do_modelo.thumbnail_url is None and not (miniaturas / "antiga.png").exists()
        assert outro.thumbnail_url and (miniaturas / "outra.png").exists()

    def test_outro_cadastro_do_mesmo_relatorio_sem_modelo_tambem_perde(self, client, db_session, cena, miniaturas):
        original = db_session.get(Report, cena["rel1"]["id"])
        copia = Report(
            collection_id=original.collection_id, name="Copia", powerbi_connection_id=original.powerbi_connection_id,
            pbi_workspace_id=original.pbi_workspace_id, pbi_report_id=original.pbi_report_id, pbi_dataset_id=None,
        )
        db_session.add(copia)
        db_session.commit()
        _com_miniatura(db_session, miniaturas, copia.id)

        _ligar(client, cena, [])

        db_session.refresh(copia)
        assert copia.thumbnail_url is None and not (miniaturas / "antiga.png").exists()

    def test_apontar_um_cadastro_para_o_modelo_filtrado_apaga(self, client, db_session, cena, miniaturas):
        _ligar(client, cena, [])
        relatorio = _com_miniatura(db_session, miniaturas, cena["rel2"]["id"])
        url = f"/workspaces/{cena['workspace']['id']}/reports/{relatorio.id}"

        resposta = client.put(url, json={"pbi_dataset_id": "ds-1"}, headers=cena["admin"])

        assert resposta.status_code == 200, resposta.text
        assert resposta.json()["thumbnail_url"] is None and not (miniaturas / "antiga.png").exists()

    def test_sincronizacao_que_aponta_o_modelo_filtrado_apaga(self, client, db_session, cena, miniaturas):
        _ligar(client, cena, [])
        relatorio = _com_miniatura(db_session, miniaturas, cena["rel2"]["id"])
        relatorio.source = "sync"
        db_session.commit()
        conexao = type("C", (), {"id": relatorio.powerbi_connection_id})()
        listado = [{"id": relatorio.pbi_report_id, "name": relatorio.name, "datasetId": "ds-1"}]

        catalog_sync._sync_reports(
            db_session, conexao, {"id": relatorio.pbi_workspace_id, "name": "W"}, listado, relatorio.collection_id, catalog_sync.SyncCounts()
        )
        db_session.commit()

        assert relatorio.thumbnail_url is None and not (miniaturas / "antiga.png").exists()

    def test_reverter_pela_auditoria_para_o_modelo_filtrado_apaga(self, client, db_session, cena, miniaturas):
        _ligar(client, cena, [])
        relatorio = _com_miniatura(db_session, miniaturas, cena["rel2"]["id"])
        registro = type("L", (), {"entity_id": str(relatorio.id)})()
        mudanca = {"kind": audit_revert.REPORT_UPDATE, "fields": {"pbi_dataset_id": {"before": "ds-1", "after": "ds-2"}}}

        with patch.object(audit_revert, "_report_for", return_value=relatorio):
            audit_revert.apply_revert(db_session, registro, mudanca)
        db_session.commit()

        assert relatorio.thumbnail_url is None and not (miniaturas / "antiga.png").exists()


class TestItemDeTvDeAntesDoFiltro:
    def test_as_mensagens_mandam_remover_e_adicionar_de_novo(self, client, db_session, cena):
        _preparar(client, db_session, cena)
        tv, item = _tv(db_session, cena, montador=None, funcao=None)
        from app.routers import tvs

        with pytest.raises(HTTPException) as erro:
            tvs.item_embed(item.id, db_session, tv)
        assert erro.value.status_code == 403 and "remova este item da programação e adicione de novo" in erro.value.detail

        with pytest.raises(tv_images.TvImageError) as imagem:
            tv_images.filter_identity(db_session, item, db_session.get(Report, item.report_id))
        assert "Remova este item da programação e adicione de novo" in str(imagem.value)
        assert "quem escolheu" not in str(imagem.value)

        corpo = {"items": [{"kind": "report_page", "seconds": 15, "report_id": cena["rel1"]["id"], "page_name": "P1"}]}
        with patch.object(tvs, "_is_rls", return_value=True):
            resposta = client.put(f"/tvs/{tv.id}/items", json=corpo, headers=cena["admin"])
        assert resposta.status_code == 400
        assert "Remova este item da programação e adicione de novo" in resposta.json()["detail"]


def test_miniatura_de_cadastro_sem_modelo_pergunta_ao_power_bi(monkeypatch):
    """Cadastro sem o modelo preenchido: vale o modelo que o Power BI informa, e sem resposta bloqueia."""
    from types import SimpleNamespace

    from app.core import data_filter as df

    report = SimpleNamespace(pbi_dataset_id=None, pbi_workspace_id="ws", pbi_report_id="rep")
    monkeypatch.setattr(df, "has_filter", lambda db, r: False)
    monkeypatch.setattr(df, "settings_for_model", lambda db, guid: [object()] if guid == "com-filtro" else [])
    db = SimpleNamespace(query=lambda *a: SimpleNamespace(first=lambda: (1,)))

    for answer, blocked in (({"datasetId": "com-filtro"}, True), ({"datasetId": "outro"}, False), ({}, True)):
        monkeypatch.setattr(df.powerbi, "get_report_details", lambda *a, answer=answer: answer)
        assert df.thumbnail_blocked(db, None, report) is blocked

    def fail(*a):
        raise df.powerbi.PowerBIError("fora do ar")

    monkeypatch.setattr(df.powerbi, "get_report_details", fail)
    assert df.thumbnail_blocked(db, None, report) is True
