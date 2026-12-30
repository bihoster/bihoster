"""Listas do filtro de dados (colunas e valores do modelo) e horario por grupo ou pessoa num relatorio. O Power BI e sempre
simulado e os dados sao ficticios."""

import base64
import json
from datetime import datetime, timezone
from unittest.mock import patch

from app.core import chat_dataset, data_filter, powerbi, report_layout, report_schedule
from app.models.report_schedule import ReportSubjectScheduleRange
from tests.test_data_filter import _url, _v
from tests.test_dataset_security import _entrar_no_grupo, cena  # noqa: F401

ESQUEMA = chat_dataset.DatasetSchema(
    tables=(chat_dataset.SchemaTable(name="Dim Empresa", columns=(chat_dataset.SchemaColumn(name="Nome", data_type="texto", distinct=None),), measures=()),)
)
LINHAS = [{"[Nome]": "Beta"}, {"[Nome]": "Alfa"}, {"[Nome]": "com|barra"}, {"[Nome]": None}, {"[Nome]": 7.0}, {"[Nome]": 1.5}]
COLUNA = {"table": "Dim Empresa", "column": "Nome"}


def _valores(client, cena, quem="admin", **extra):
    return client.post(_url(cena, sufixo="/values"), json={**COLUNA, **extra}, headers=cena[quem])


def _lendo(linhas=LINHAS, erro=None):
    consulta = patch.object(powerbi, "execute_dax_query_strict", side_effect=erro) if erro else patch.object(powerbi, "execute_dax_query_strict", return_value=linhas)
    return patch.object(chat_dataset, "_read_schema", side_effect=erro, return_value=ESQUEMA), consulta


class TestListas:
    def test_le_uma_vez_guarda_e_continua_valendo_quando_o_power_bi_recusa(self, client, cena):
        esquema, consulta = _lendo()
        with esquema, consulta as chamada:
            resposta = _valores(client, cena)
        assert resposta.status_code == 200
        assert resposta.json()["values"] == ["7", "Alfa", "Beta"]
        assert "ficaram de fora" in resposta.json()["message"]
        assert chamada.call_args.args[3] == "EVALUATE TOPN(1001, DISTINCT('Dim Empresa'[Nome]))"

        esquema, consulta = _lendo(erro=powerbi.PowerBIError("RLS"))
        with esquema, consulta:
            guardada = _valores(client, cena)
            relida = _valores(client, cena, reload=True, add="Gama")
            with patch.object(report_layout, "get_slicers", return_value=None):
                colunas = client.get(_url(cena, sufixo="/columns"), headers=cena["admin"]).json()
        assert guardada.json()["values"] == ["7", "Alfa", "Beta"]
        assert relida.json()["values"] == ["7", "Alfa", "Beta", "Gama"] and relida.json()["message"]
        assert colunas["columns"] == [{"table": "Dim Empresa", "column": "Nome", "saved": 4, "slicer_pages": []}] and colunas["message"]

    def test_sem_leitura_e_sem_lista_guardada_recusa(self, client, cena):
        esquema, consulta = _lendo(erro=powerbi.PowerBIError("RLS"))
        with esquema, consulta:
            assert _valores(client, cena).status_code == 409

    def test_coluna_que_o_modelo_nao_tem_nao_vai_para_o_dax(self, client, cena):
        esquema, consulta = _lendo()
        with esquema, consulta as chamada:
            resposta = client.post(_url(cena, sufixo="/values"), json={"table": "X'", "column": "y]"}, headers=cena["admin"])
        assert resposta.status_code == 404
        chamada.assert_not_called()

    def test_so_quem_cuida_da_seguranca_do_modelo(self, client, cena):
        assert _valores(client, cena, "ana").status_code == 403
        assert client.get(_url(cena, sufixo="/columns"), headers=cena["ana"]).status_code == 403

    def test_valor_acrescentado_invalido(self, client, cena):
        assert _valores(client, cena, add="a|b").status_code == 422


class TestDaxComNomesReais:
    def test_um_dax_por_tabela_ligando_os_campos_com_e(self, client, cena):
        campos = [
            {"key": "empresa", "label": "Empresa", "table": "Dim Empresa", "column": "Nome"},
            {"key": "uf", "label": "UF", "table": "Dim Empresa", "column": "UF]"},
        ]
        saida = client.put(_url(cena), json={"role_name": "Filtro", "fields": campos, "values": [_v(cena["ana_u"], "uf", "ES")]}, headers=cena["admin"]).json()

        assert "'Dim Empresa'[Nome]" in saida["fields"][0]["dax"]
        assert saida["fields"][1]["column"] == "UF]"
        assert len(saida["table_dax"]) == 1
        assert "&& (" in saida["table_dax"][0]["dax"] and "'Dim Empresa'[UF]]]" in saida["table_dax"][0]["dax"]

    def test_campo_antigo_sem_coluna_continua_valendo(self):
        assert "Empresa[Nome]" in data_filter.suggested_dax("empresa")
        assert data_filter.table_dax([{"key": "empresa", "label": "Empresa"}]) == []


class TestHorarioPorGrupoOuPessoa:
    SEGUNDA_10H = datetime(2026, 12, 28, 13, 0, tzinfo=timezone.utc)

    def _rota(self, cena, tipo, sujeito):
        return f"/access-schedules/reports/{cena['rel1']['id']}/{tipo}/{sujeito.id}"

    def _faixa(self, inicio, fim):
        return {"ranges": [{"days": [0, 1, 2, 3, 4, 5, 6], "start": inicio, "end": fim}]}

    def _pode(self, db_session, cena, quem):
        return report_schedule.evaluate_report_schedule(db_session, cena[quem], cena["rel1"]["id"], now=self.SEGUNDA_10H).allowed

    def test_vale_so_para_quem_recebeu_a_faixa_e_a_da_pessoa_substitui_a_do_grupo(self, client, db_session, cena):
        _entrar_no_grupo(db_session, cena["regional"], cena["ana_u"])
        _entrar_no_grupo(db_session, cena["regional"], cena["beto_u"])
        assert client.put(self._rota(cena, "groups", cena["regional"]), json=self._faixa("22:00", "23:00"), headers=cena["admin"]).status_code == 200

        assert not self._pode(db_session, cena, "ana_u")
        assert not self._pode(db_session, cena, "beto_u")
        assert self._pode(db_session, cena, "caio_u")

        assert client.put(self._rota(cena, "users", cena["ana_u"]), json=self._faixa("00:00", "24:00"), headers=cena["admin"]).status_code == 200
        assert self._pode(db_session, cena, "ana_u")
        assert not self._pode(db_session, cena, "beto_u")
        assert client.get(self._rota(cena, "users", cena["ana_u"]), headers=cena["admin"]).json()["ranges"]

    def test_administrador_nunca_e_limitado_e_quem_nao_pode_nao_mexe(self, client, db_session, cena):
        client.put(self._rota(cena, "users", cena["admin_u"]), json=self._faixa("22:00", "23:00"), headers=cena["admin"])

        assert self._pode(db_session, cena, "admin_u")
        assert client.put(self._rota(cena, "users", cena["ana_u"]), json=self._faixa("08:00", "09:00"), headers=cena["ana"]).status_code == 403
        assert client.put(self._rota(cena, "outros", cena["ana_u"]), json=self._faixa("08:00", "09:00"), headers=cena["admin"]).status_code == 422

    def test_excluir_o_relatorio_apaga_as_faixas(self, client, db_session, cena):
        client.put(self._rota(cena, "users", cena["ana_u"]), json=self._faixa("08:00", "09:00"), headers=cena["admin"])

        rota = f"/workspaces/{cena['workspace']['id']}/reports/{cena['rel1']['id']}"
        assert client.delete(rota, headers=cena["admin"]).status_code == 204
        assert db_session.query(ReportSubjectScheduleRange).count() == 0


def _parte(caminho, dados):
    return {"path": caminho, "payload": base64.b64encode(json.dumps(dados).encode()).decode()}


def _coluna(tabela, coluna):
    return {"Column": {"Expression": {"SourceRef": {"Entity": tabela}}, "Property": coluna}}


class TestSegmentadores:
    def test_le_so_os_segmentadores_no_formato_pbir(self):
        visual = lambda tipo, campo: {"visual": {"visualType": tipo, "query": {"queryState": {"Values": {"projections": [{"field": campo}]}}}}}
        partes = [
            _parte("definition/pages/p1/page.json", {"name": "p1", "displayName": "Resumo"}),
            _parte("definition/pages/p1/visuals/a/visual.json", visual("slicer", _coluna("Empresas", "Empresa"))),
            _parte("definition/pages/p1/visuals/b/visual.json", visual("tableEx", _coluna("Vendas", "Valor"))),
            _parte("definition/pages/p1/visuals/c/visual.json", visual("advancedSlicerVisual", _coluna("Local", "UF"))),
        ]

        assert report_layout.parse_slicers(partes) == [("Empresas", "Empresa", "Resumo"), ("Local", "UF", "Resumo")]

    def test_le_o_formato_legado(self):
        config = {"singleVisual": {"visualType": "slicer", "prototypeQuery": {
            "From": [{"Name": "e", "Entity": "Empresas"}],
            "Select": [{"Column": {"Expression": {"SourceRef": {"Source": "e"}}, "Property": "Empresa"}}],
        }}}
        partes = [_parte("report.json", {"sections": [{"name": "s1", "displayName": "Resumo", "visualContainers": [{"config": json.dumps(config)}]}]})]

        assert report_layout.parse_slicers(partes) == [("Empresas", "Empresa", "Resumo")]

    def test_a_lista_de_colunas_marca_as_que_tem_segmentador(self, client, cena):
        achados = [report_layout.Slicer("Dim Empresa", "Nome", "Resumo"), report_layout.Slicer("Outra", "Oculta", "Resumo")]
        with patch.object(chat_dataset, "_read_schema", return_value=ESQUEMA), patch.object(report_layout, "get_slicers", return_value=achados):
            saida = client.get(_url(cena, sufixo="/columns"), headers=cena["admin"]).json()

        assert saida["columns"] == [{"table": "Dim Empresa", "column": "Nome", "saved": None, "slicer_pages": ["Resumo"]}]
        assert saida["slicers_read"] is True

    def test_sem_acesso_as_paginas_continua_com_as_colunas_do_modelo(self, client, cena):
        with patch.object(chat_dataset, "_read_schema", return_value=ESQUEMA), patch.object(report_layout, "get_slicers", return_value=None):
            saida = client.get(_url(cena, sufixo="/columns"), headers=cena["admin"]).json()

        assert saida["columns"][0]["slicer_pages"] == [] and saida["slicers_read"] is False
