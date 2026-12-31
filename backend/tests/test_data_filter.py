"""Filtro de dados por grupo e pessoa (customData). A API do Power BI e sempre simulada e os dados sao ficticios.

O que mais importa: falha fechada (sem valor, acima do limite ou modelo sem exigencia de identidade = nada sai) e nenhum
token dividido entre pessoas com valores diferentes."""

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import text

from app.core import data_filter, dataset_security, powerbi as powerbi_core, rls_output
from app.models.audit_log import AuditLog
from app.models.catalog_sync import DatasetFilterSettings, DatasetFilterValue, DatasetRoleGrant, PbiDataset
from app.models.report import Report
from app.routers import powerbi as embed_router
from tests.test_dataset_security import _abrir, _entrar_no_grupo, cena  # noqa: F401
from tests.test_powerbi_cache_sharing import _embed, _token

from app.routers import powerbi as powerbi_router

CAMPOS = [{"key": "empresa", "label": "Empresa"}, {"key": "unidade", "label": "Unidade"}]


def _url(cena, dataset="ds1", sufixo=""):
    return f"/catalog/datasets/{cena[dataset].id}/data-filter{sufixo}"


def _v(sujeito, campo, valor=None, *, grupo=False):
    base = {("group_id" if grupo else "user_id"): sujeito.id, "field_key": campo}
    return {**base, "all_values": True} if valor is None else {**base, "value": valor}


def _ligar(client, cena, valores, campos=CAMPOS, funcao="Filtro"):
    return client.put(_url(cena), json={"role_name": funcao, "fields": campos, "values": valores}, headers=cena["admin"])


def _completo(cena, quem="ana_u", empresa="Alfa"):
    return [_v(cena[quem], "empresa", empresa), _v(cena[quem], "unidade")]


def _gerador():
    g = MagicMock(side_effect=lambda *a, **k: _token(f"tok-{len(g.mock_calls)}"))
    return g


class TestEmbed:
    def test_soma_grupos_e_pessoa_no_custom_data_com_a_funcao_e_o_email(self, client, db_session, cena):
        _entrar_no_grupo(db_session, cena["regional"], cena["ana_u"])
        assert _ligar(client, cena, [
            _v(cena["regional"], "empresa", "Beta", grupo=True), _v(cena["ana_u"], "empresa", "Alfa"),
            _v(cena["ana_u"], "empresa", "Beta"), _v(cena["regional"], "unidade", grupo=True), _v(cena["ana_u"], "unidade", "Sul"),
        ]).status_code == 200

        resposta, gerador = _abrir(client, cena, "ana")

        assert resposta.status_code == 200
        kwargs = gerador.call_args.kwargs
        assert kwargs["custom_data"] == "|empresa:Alfa|empresa:Beta|unidade:*|"
        assert kwargs["roles"] == ["Filtro"] and kwargs["username"] == "ana@example.com" and kwargs["dataset_id"] == "ds-1"

    def test_quem_nao_tem_valor_no_campo_ve_tudo_dele(self, client, cena):
        _ligar(client, cena, [_v(cena["ana_u"], "empresa", "Alfa")])

        for quem, esperado in (("ana", "|empresa:Alfa|unidade:*|"), ("beto", "|empresa:*|unidade:*|"), ("admin", "|empresa:*|unidade:*|")):
            resposta, gerador = _abrir(client, cena, quem)
            assert resposta.status_code == 200
            assert gerador.call_args.kwargs["custom_data"] == esperado

    def test_filtro_sem_nenhum_valor_ja_vale(self, client, db_session, cena):
        _ligar(client, cena, [])

        assert dataset_security.has_mapping(db_session, db_session.get(Report, cena["rel1"]["id"]))
        resposta, gerador = _abrir(client, cena, "ana")
        assert resposta.status_code == 200 and gerador.call_args.kwargs["custom_data"] == "|empresa:*|unidade:*|"

    def test_acima_de_mil_caracteres_nega_sem_truncar(self, client, cena):
        valores = [_v(cena["ana_u"], "empresa", f"{i:02d}" + "x" * 90) for i in range(12)] + [_v(cena["ana_u"], "unidade")]
        _ligar(client, cena, valores)

        resposta, gerador = _abrir(client, cena, "ana")

        assert resposta.status_code == 403 and "1000" in resposta.json()["detail"]
        gerador.assert_not_called()

    def test_funcao_ainda_nao_publicada_abre_sem_filtro_e_nao_guarda_o_token(self, client, db_session, cena):
        cena["ds1"].is_effective_identity_required = False
        db_session.commit()
        _ligar(client, cena, _completo(cena))

        for _ in range(2):
            gerador = _gerador()
            resposta = _embed(client, cena["ana"], cena["workspace"], cena["rel1"], generate=gerador, rls=False)
            assert resposta.status_code == 200
            assert "custom_data" not in gerador.call_args.kwargs and gerador.call_args.kwargs["dataset_id"] is None
            gerador.assert_called_once()
        assert client.get(_url(cena), headers=cena["admin"]).json()["active"] is False

        gerador = _gerador()
        resposta = _embed(client, cena["ana"], cena["workspace"], cena["rel1"], generate=gerador, rls=True)
        assert resposta.status_code == 200 and gerador.call_args.kwargs["custom_data"] == "|empresa:Alfa|unidade:*|"

    def test_depois_que_valeu_funcao_sumida_bloqueia(self, client, db_session, cena):
        cena["ds1"].is_effective_identity_required = False
        db_session.commit()
        _ligar(client, cena, _completo(cena))
        assert _abrir(client, cena, "ana")[0].status_code == 200
        assert client.get(_url(cena), headers=cena["admin"]).json()["active"] is True
        powerbi_router._report_static_cache.clear()
        powerbi_router._embed_cache.clear()
        gerador = _gerador()

        resposta = _embed(client, cena["ana"], cena["workspace"], cena["rel1"], generate=gerador, rls=False)

        assert resposta.status_code == 403
        gerador.assert_not_called()

    def test_mudar_valor_gera_token_novo_e_pessoas_nao_dividem(self, client, db_session, cena):
        _ligar(client, cena, _completo(cena) + _completo(cena, "beto_u"))
        gerador = _gerador()

        a1, _ = _abrir(client, cena, "ana", gerador=gerador)
        b1, _ = _abrir(client, cena, "beto", gerador=gerador)
        a2, _ = _abrir(client, cena, "ana", gerador=gerador)
        assert gerador.call_count == 2 and a1.json() == a2.json() and a1.json() != b1.json()

        # Mudanca direto no banco (sem limpar o cache pela rota): a chave tem o customData
        linha = db_session.query(DatasetFilterValue).filter_by(user_id=cena["ana_u"].id, field_key="empresa").one()
        linha.value = "Gama"
        db_session.commit()
        _abrir(client, cena, "ana", gerador=gerador)

        assert gerador.call_args.kwargs["custom_data"] == "|empresa:Gama|unidade:*|"

    def test_relatorio_que_cita_o_mesmo_modelo_por_outro_workspace_tambem_e_filtrado(self, client, db_session, cena):
        _ligar(client, cena, [])
        relatorio = db_session.get(Report, cena["rel1"]["id"])
        relatorio.pbi_workspace_id = "outro-ws"
        relatorio.pbi_dataset_id = "DS-1"
        db_session.commit()

        assert data_filter.has_filter(db_session, relatorio)
        resposta, gerador = _abrir(client, cena, "ana")
        assert resposta.status_code == 200 and gerador.call_args.kwargs["custom_data"] == "|empresa:*|unidade:*|"

    def test_filtro_e_funcoes_juntos_no_banco_negam(self, client, db_session, cena):
        _ligar(client, cena, _completo(cena))
        db_session.add(DatasetRoleGrant(dataset_id=cena["ds1"].id, user_id=cena["ana_u"].id, pbi_role="Tudo"))
        db_session.commit()

        resposta, gerador = _abrir(client, cena, "ana")

        assert resposta.status_code == 403
        gerador.assert_not_called()

    def test_caminho_sem_custom_data_nao_gera_token(self, client, db_session, cena):
        _ligar(client, cena, _completo(cena))
        relatorio = db_session.get(Report, cena["rel1"]["id"])
        embed_router._report_static_cache[(relatorio.collection_id, relatorio.id)] = (datetime.max.replace(tzinfo=timezone.utc), {"embed_url": "u", "needs_identity": True})
        gerador = MagicMock()

        with patch.object(powerbi_core, "generate_embed_token", gerador):
            with pytest.raises(powerbi_core.DataFilterBlocked):
                embed_router._generate_embed_config(MagicMock(), relatorio.collection_id, relatorio, None)
        embed_router._report_static_cache.clear()
        gerador.assert_not_called()

    def test_token_do_power_bi_leva_o_custom_data_na_identidade(self):
        resposta = MagicMock(status_code=200)
        resposta.json.return_value = {"token": "t"}
        with patch.object(powerbi_core, "_headers", return_value={}), patch.object(powerbi_core._http, "post", return_value=resposta) as post:
            powerbi_core.generate_embed_token(MagicMock(), "w", "r", "d", "u@e", ["F"], custom_data="|a:1|")
            assert post.call_args.kwargs["json"]["identities"] == [
                {"username": "u@e", "roles": ["F"], "datasets": ["d"], "customData": "|a:1|"}
            ]
            with pytest.raises(powerbi_core.PowerBIError):
                powerbi_core.generate_embed_token(MagicMock(), "w", "r", None, None, ["F"], custom_data="|a:1|")
            assert post.call_count == 1

    def test_identidade_de_saida_leva_o_custom_data_de_quem_recebe(self, client, db_session, cena):
        _ligar(client, cena, _completo(cena))
        relatorio = db_session.get(Report, cena["rel1"]["id"])
        with patch.object(rls_output, "switch_on", return_value=True):
            identidade = rls_output.identity_for_user(db_session, cena["ana_u"], relatorio)
            assert identidade.as_export_identity()["customData"] == "|empresa:Alfa|unidade:*|"
            livre = rls_output.identity_for_user(db_session, cena["beto_u"], relatorio)
            assert livre.as_export_identity()["customData"] == "|empresa:*|unidade:*|"


class TestConfiguracao:
    def test_so_quem_tem_modelo_seguranca(self, client, cena):
        assert client.get(_url(cena), headers=cena["ana"]).status_code == 403
        assert client.get(_url(cena, sufixo="/blocked"), headers=cena["ana"]).status_code == 403
        assert client.put(_url(cena), json={"role_name": "F", "fields": CAMPOS}, headers=cena["ana"]).status_code == 403
        assert client.delete(_url(cena), headers=cena["ana"]).status_code == 403

    @pytest.mark.parametrize("valor", ["", "  ", "a|b", "*", "a*", "a\nb", "a​b", None])
    def test_recusa_valor_invalido(self, client, cena, valor):
        linha = {"user_id": cena["ana_u"].id, "field_key": "empresa", "value": valor}
        assert _ligar(client, cena, [linha]).status_code == 422

    def test_recusa_chave_campo_e_sujeito_invalidos(self, client, cena):
        assert _ligar(client, cena, [], campos=[{"key": "Em|p", "label": "E"}]).status_code == 422
        assert _ligar(client, cena, [], campos=[CAMPOS[0], CAMPOS[0]]).status_code == 422
        assert _ligar(client, cena, [], campos=[]).status_code == 422
        assert _ligar(client, cena, [_v(cena["ana_u"], "outro", "x")]).status_code == 422
        assert _ligar(client, cena, [{"field_key": "empresa", "value": "x"}]).status_code == 422
        assert _ligar(client, cena, [{"user_id": 9999, "field_key": "empresa", "value": "x"}]).status_code == 404

    def test_le_o_que_gravou_com_o_dax_exato_e_audita_sem_valores(self, client, db_session, cena):
        dados = _ligar(client, cena, _completo(cena, empresa="SegredoLtda")).json()

        assert dados["enabled"] and dados["role_name"] == "Filtro" and dados["reports_count"] == 1
        assert dados["fields"][0]["dax"] == (
            'VAR d = CUSTOMDATA()\nRETURN CONTAINSSTRINGEXACT(d, "|empresa:*|") || '
            'CONTAINSSTRINGEXACT(d, "|empresa:" & Empresa[Nome] & "|")'
        )
        assert [v["value"] for v in dados["values"]] == ["SegredoLtda", None]
        linha = db_session.query(AuditLog).filter_by(entity="dataset_data_filter").one()
        assert "SegredoLtda" not in (linha.details or "")

    def test_exclusivo_com_o_mapeamento_de_funcoes_nos_dois_sentidos(self, client, db_session, cena):
        funcoes = f"/catalog/datasets/{cena['ds1'].id}/security"
        grant = {"grants": [{"user_id": cena["ana_u"].id, "pbi_role": "A"}]}
        _ligar(client, cena, [])
        assert client.put(funcoes, json=grant, headers=cena["admin"]).status_code == 409
        assert client.put(funcoes, json={"grants": []}, headers=cena["admin"]).status_code == 200

        assert client.delete(_url(cena), headers=cena["admin"]).status_code == 204
        assert client.put(funcoes, json=grant, headers=cena["admin"]).status_code == 200
        assert _ligar(client, cena, []).status_code == 409

    def test_o_mesmo_modelo_noutro_cadastro_nao_recebe_segunda_configuracao(self, client, db_session, cena):
        copia = PbiDataset(connection_id=cena["ds1"].connection_id, pbi_workspace_id="outro", pbi_dataset_id="ds-1", name="Copia")
        db_session.add(copia)
        db_session.commit()
        _ligar(client, cena, [])

        url = f"/catalog/datasets/{copia.id}/data-filter"
        assert client.put(url, json={"role_name": "F", "fields": CAMPOS}, headers=cena["admin"]).status_code == 409
        assert client.get(url, headers=cena["admin"]).json()["configured_on_dataset_id"] == cena["ds1"].id

    def test_quem_ficaria_sem_abrir(self, client, cena):
        demais = [_v(cena["ana_u"], "empresa", f"{i:02d}" + "x" * 90) for i in range(12)]
        _ligar(client, cena, demais)

        nomes = {p["email"] for p in client.get(_url(cena, sufixo="/blocked"), headers=cena["admin"]).json()}

        assert "ana@example.com" in nomes and "beto@example.com" not in nomes

    def test_desligar_apaga_tudo_e_volta_ao_de_antes(self, client, db_session, cena):
        _ligar(client, cena, _completo(cena))
        client.delete(_url(cena), headers=cena["admin"])

        resposta, gerador = _abrir(client, cena, "beto")

        assert resposta.status_code == 200 and "custom_data" not in gerador.call_args.kwargs
        assert db_session.query(DatasetFilterSettings).count() == 0 and db_session.query(DatasetFilterValue).count() == 0


class TestLimpeza:
    def test_excluir_grupo_e_pessoa_apaga_os_valores(self, client, db_session, cena):
        _ligar(client, cena, [_v(cena["regional"], "empresa", "A", grupo=True), _v(cena["beto_u"], "empresa", "B")])

        assert client.delete(f"/groups/{cena['regional'].id}", headers=cena["admin"]).status_code == 204
        assert db_session.query(DatasetFilterValue).count() == 1
        assert client.delete(f"/users/{cena['beto_u'].id}", headers=cena["admin"]).status_code == 204
        assert db_session.query(DatasetFilterValue).count() == 0

    def test_excluir_o_modelo_no_banco_leva_o_filtro_junto(self, client, db_session, cena):
        _ligar(client, cena, _completo(cena))
        db_session.commit()
        db_session.execute(text("PRAGMA foreign_keys=ON"))

        db_session.execute(text("DELETE FROM pbi_datasets WHERE id = :i"), {"i": cena["ds1"].id})

        assert db_session.execute(text("SELECT COUNT(*) FROM dataset_filter_settings")).scalar() == 0
        assert db_session.execute(text("SELECT COUNT(*) FROM dataset_filter_values")).scalar() == 0
