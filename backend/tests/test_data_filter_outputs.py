"""Filtro de dados (customData) nas saidas (exportacao, e-mail, assinatura, Modo TV) e nos caminhos que consultam o modelo sem
identidade (chat, alertas, medidas, miniatura, aquecimento), que nao podem ler nada. Power BI sempre simulado, dados ficticios."""

import json
from datetime import timedelta
from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException

from app.core import alert_runner, cache_warmup, chat_dataset, powerbi as powerbi_core, report_delivery, rls_output, tv_images
from app.models.alert import ReportAlert
from app.models.catalog_sync import DatasetFilterSettings, DatasetFilterValue, PbiDataset
from app.models.report import Report
from app.models.tv import Tv, TvItem
from app.models.user import User
from app.routers import powerbi as embed_router
from tests.test_data_filter import _completo, _ligar as _ligar_filtro
from tests.test_dataset_security import cena  # noqa: F401  (cena e fixture)
from tests.test_powerbi_cache_sharing import _token
from tests.test_rls_output import _exportar, _ligar as _ligar_saida, _montar_rls, _pbi_com_rls, _sincrono
from tests.test_subscription_runner import entrega, limpa_estado, recarregar, rodar  # noqa: F401
from tests.test_tvs import PNG

ALFA = "|empresa:Alfa|unidade:*|"
BETA = "|empresa:Beta|unidade:*|"


def _rel(db_session, cena):
    return db_session.get(Report, cena["rel1"]["id"])


def _sem_identidade():
    return (
        patch.object(powerbi_core, "get_report_details", return_value={"embedUrl": "https://embed/x"}),
        patch.object(powerbi_core, "dataset_requires_effective_identity", return_value=False),
        patch.object(powerbi_core, "list_pages", return_value=[]),
    )


def _mudar_empresa(db_session, pessoa, valor):
    linha = db_session.query(DatasetFilterValue).filter_by(user_id=pessoa.id, field_key="empresa").one()
    linha.value = valor
    db_session.commit()


def _preparar(client, db_session, cena, *, chave=True):
    """Filtro ligado no ds-1: o administrador e a Ana veem Alfa, o Beto ve Beta, o Caio nao tem valor."""
    valores = _completo(cena, "admin_u") + _completo(cena) + _completo(cena, "beto_u", "Beta")
    assert _ligar_filtro(client, cena, valores).status_code == 200
    if chave:
        _ligar_saida(db_session)


class TestExportacaoEEnvio:
    def test_o_arquivo_leva_o_custom_data_de_quem_exporta(self, client, db_session, cena, monkeypatch):
        _preparar(client, db_session, cena)

        resposta, exportador = _exportar(client, cena, "admin", monkeypatch)

        assert resposta.status_code == 202, resposta.text
        assert exportador.call_args.kwargs["identities"] == [
            {"username": "admin@example.com", "roles": ["Filtro"], "datasets": ["ds-1"], "customData": ALFA}
        ]

    @pytest.mark.parametrize("chave,sem_valor", [(False, False), (True, True)])
    def test_chave_desligada_ou_pessoa_sem_valor_nada_sai(self, client, db_session, cena, monkeypatch, chave, sem_valor):
        _preparar(client, db_session, cena, chave=chave)
        if sem_valor:
            db_session.query(DatasetFilterValue).filter_by(user_id=cena["admin_u"].id).delete()
            db_session.commit()

        resposta, exportador = _exportar(client, cena, "admin", monkeypatch)

        assert resposta.status_code == 400
        exportador.assert_not_called()

    def test_modelo_que_nao_exige_identidade_nao_exporta(self, client, db_session, cena, monkeypatch):
        _preparar(client, db_session, cena)
        _sincrono(monkeypatch)
        exportador = MagicMock()
        p1, p2, p3 = _sem_identidade()
        url = f"/workspaces/{cena['workspace']['id']}/powerbi/reports/{cena['rel1']['id']}/export-download"

        with p1, p2, p3, patch.object(powerbi_core, "export_report", exportador):
            resposta = client.post(url, json={"format": "PDF"}, headers=cena["admin"])

        assert resposta.status_code == 403
        exportador.assert_not_called()

    def test_o_envio_avulso_leva_o_custom_data_do_destinatario(self, client, db_session, cena, monkeypatch):
        _preparar(client, db_session, cena)
        client.put("/settings/email/", json={"smtp_host": "smtp.x", "smtp_from_email": "r@example.com"}, headers=cena["admin"])
        _sincrono(monkeypatch)
        exportador = MagicMock(return_value=b"%PDF-falso")
        url = f"/workspaces/{cena['workspace']['id']}/powerbi/reports/{cena['rel1']['id']}/export-email"
        p1, p2, p3 = _pbi_com_rls()

        with p1, p2, p3, patch.object(powerbi_core, "export_report", exportador), patch.object(report_delivery, "send_email"):
            enviado = client.post(url, json={"to": "beto@example.com", "format": "PDF"}, headers=cena["admin"])
            recusado = client.post(url, json={"to": "caio@example.com", "format": "PDF"}, headers=cena["admin"])

        assert enviado.status_code == 202, enviado.text
        assert recusado.status_code == 400
        assert exportador.call_count == 1
        assert exportador.call_args.kwargs["identities"][0]["customData"] == BETA

    def test_conta_bloqueada_nao_recebe(self, client, db_session, cena):
        _preparar(client, db_session, cena)
        beto = db_session.get(User, cena["beto_u"].id)
        beto.is_blocked = True
        db_session.commit()

        with pytest.raises(rls_output.RlsOutputBlocked):
            rls_output.identity_for_user(db_session, beto, _rel(db_session, cena))


class TestAssinatura:
    def _montar(self, db_session, make_user, destinatarios):
        m = _montar_rls(db_session, make_user, recipients=destinatarios)
        _ligar_saida(db_session)
        db_session.add(DatasetFilterSettings(dataset_id=m.dataset.id, role_name="Filtro", fields_json=json.dumps([{"key": "empresa", "label": "Empresa"}])))
        for pessoa, valor in ((m.ana, "Alfa"), (m.beto, "Beta"), (m.criador, "Tudo")):
            db_session.add(DatasetFilterValue(dataset_id=m.dataset.id, user_id=pessoa.id, field_key="empresa", value=valor, all_values=False))
        db_session.commit()
        return m

    def test_cada_destinatario_recebe_o_seu_custom_data_e_quem_nao_tem_valor_nada(self, db_session, make_user):
        m = self._montar(db_session, make_user, ["ana@empresa.com", "beto@empresa.com", "caio@empresa.com"])
        deliver, chamadas = entrega(["ok"])

        rodar(db_session, m.sub, deliver, rls=True)

        assert [(c["recipients"], c["identities"][0]["customData"]) for c in chamadas] == [
            (["ana@empresa.com"], "|empresa:Alfa|"),
            (["beto@empresa.com"], "|empresa:Beta|"),
        ]

    def test_modelo_que_nao_exige_identidade_nao_envia(self, db_session, make_user):
        m = self._montar(db_session, make_user, ["ana@empresa.com"])
        deliver, chamadas = entrega(["ok"])

        rodar(db_session, m.sub, deliver, rls=False)

        assert chamadas == []
        assert recarregar(db_session, m.sub).last_status == "error"


def _tv(db_session, cena, montador="ana_u", funcao="Filtro"):
    numero = db_session.query(Tv).count()
    tv = Tv(name=f"TV {numero}", link_secret=f"l{numero}", code_secret=f"c{numero}")
    db_session.add(tv)
    db_session.commit()
    item = TvItem(
        tv_id=tv.id, position=0, kind="report_page", seconds=15, report_id=cena["rel1"]["id"], page_name="P1", display_mode="image",
        rls_role=funcao, rls_role_user_id=cena[montador].id if montador else None,
    )
    db_session.add(item)
    db_session.commit()
    return tv, item


def _baixar(db_session, itens):
    exportador = MagicMock(return_value=PNG)
    p1, p2, p3 = _pbi_com_rls()
    with p1, p2, p3, patch.object(powerbi_core, "export_report", exportador):
        tv_images.refresh_items(db_session, list(itens))
    return exportador


class TestImagemDaTv:
    def test_valores_diferentes_nao_dividem_a_imagem_e_iguais_dividem(self, client, db_session, cena):
        _preparar(client, db_session, cena)
        _, ana = _tv(db_session, cena)
        _, admin = _tv(db_session, cena, "admin_u")  # mesmos valores da Ana
        _, beto = _tv(db_session, cena, "beto_u")

        exportador = _baixar(db_session, [ana, admin, beto])

        identidades = [c.kwargs["identities"][0] for c in exportador.call_args_list]
        assert sorted(i["customData"] for i in identidades) == [ALFA, BETA]
        assert {i["username"] for i in identidades} == {"bihoster-funcoes"}
        assert tv_images.file_mark(ana.image_file) == tv_images.file_mark(admin.image_file) != tv_images.file_mark(beto.image_file)
        assert all(tv_images.servable_image_path(db_session, i) for i in (ana, admin, beto))

    @pytest.mark.parametrize("mudanca", ["valor", "sem_valor", "chave", "desligar_filtro", "bloqueio"])
    def test_imagem_feita_com_valores_antigos_nao_sai_e_e_apagada(self, client, db_session, cena, mudanca):
        _preparar(client, db_session, cena)
        _, item = _tv(db_session, cena)
        _baixar(db_session, [item])
        arquivo = tv_images.image_path(item)
        if mudanca == "valor":
            _mudar_empresa(db_session, cena["ana_u"], "Gama")
        elif mudanca == "sem_valor":
            db_session.query(DatasetFilterValue).filter_by(user_id=cena["ana_u"].id).delete()
        elif mudanca == "chave":
            _ligar_saida(db_session, False)
        elif mudanca == "desligar_filtro":
            db_session.query(DatasetFilterValue).delete()
            db_session.query(DatasetFilterSettings).delete()
        else:
            db_session.get(User, cena["ana_u"].id).is_blocked = True
        db_session.commit()

        assert tv_images.servable_image_path(db_session, item) is None
        assert tv_images.needs_image(item, None, tv_images.datetime.now(tv_images.timezone.utc) + timedelta(hours=1))

        # A nova tentativa falha (ou troca o arquivo): o antigo nao fica
        with patch.object(powerbi_core, "export_report", side_effect=powerbi_core.PowerBIError("falhou")):
            p1, p2, p3 = _pbi_com_rls()
            with p1, p2, p3:
                tv_images.refresh_items(db_session, [item])
        assert item.image_file is None and not arquivo.exists()

    def test_imagem_de_antes_do_filtro_nao_sai(self, client, db_session, cena):
        _, item = _tv(db_session, cena, montador=None, funcao=None)
        with patch.object(powerbi_core, "export_report", return_value=PNG):
            tv_images.refresh_items(db_session, [item])
        assert tv_images.servable_image_path(db_session, item)

        _preparar(client, db_session, cena)

        assert tv_images.servable_image_path(db_session, item) is None
        exportador = _baixar(db_session, [item])
        exportador.assert_not_called()
        assert item.image_file is None

    def test_modelo_que_nao_exige_identidade_nao_baixa(self, client, db_session, cena):
        _preparar(client, db_session, cena)
        _, item = _tv(db_session, cena)
        exportador = MagicMock()
        p1, p2, p3 = _sem_identidade()

        with p1, p2, p3, patch.object(powerbi_core, "export_report", exportador):
            tv_images.refresh_items(db_session, [item])

        exportador.assert_not_called()
        assert item.image_file is None and item.image_error

    def test_rotas_da_tv_e_previa_so_para_os_mesmos_valores(self, client, db_session, cena):
        _preparar(client, db_session, cena)
        tv = client.post("/tvs/", json={"name": "Sala"}, headers=cena["admin"]).json()
        p1, p2, p3 = _pbi_com_rls()
        corpo = {"items": [{"kind": "report_page", "seconds": 15, "report_id": cena["rel1"]["id"], "page_name": "P1", "rls_role": "Filtro"}]}
        with p1, p2, p3:
            funcoes = client.get(f"/tvs/report-rls/{cena['rel1']['id']}", headers=cena["admin"]).json()
            salvo = client.put(f"/tvs/{tv['id']}/items", json=corpo, headers=cena["admin"])
        assert funcoes == {"rls": True, "switch_on": True, "roles": ["Filtro"]}
        assert salvo.status_code == 200, salvo.text
        item = db_session.query(TvItem).one()
        _baixar(db_session, [item])
        codigo = client.get(f"/tvs/{tv['id']}/code", headers=cena["admin"]).json()["code"]
        aparelho = {"Authorization": f"Bearer {client.post('/tv-player/connect', json={'code': codigo}).json()['token']}"}
        previa = f"/tvs/{tv['id']}/items/{item.id}/image"

        assert client.get(f"/tv-player/items/{item.id}/image", headers=aparelho).status_code == 200
        assert client.get(previa, headers=cena["admin"]).status_code == 200

        _mudar_empresa(db_session, cena["admin_u"], "Beta")

        assert client.get(f"/tv-player/items/{item.id}/image", headers=aparelho).status_code == 404
        assert client.get("/tv-player/playlist", headers=aparelho).json()["items"][0]["image_version"] is None
        assert client.get(previa, headers=cena["admin"]).status_code == 404

        _baixar(db_session, [item])  # agora com Beta
        _mudar_empresa(db_session, cena["admin_u"], "Alfa")
        assert client.get(previa, headers=cena["admin"]).status_code == 404

    def test_previa_de_item_montado_por_outra_pessoa_com_outros_valores_e_negada(self, client, db_session, cena):
        _preparar(client, db_session, cena)
        tv, item = _tv(db_session, cena, "beto_u")
        _baixar(db_session, [item])

        resposta = client.get(f"/tvs/{tv.id}/items/{item.id}/image", headers=cena["admin"])

        assert resposta.status_code == 403


class TestTvAoVivo:
    def _embed(self, db_session, cena, tv, item, gerador):
        from app.routers import tvs

        p1, p2, _ = _pbi_com_rls()
        with p1, p2, patch.object(powerbi_core, "generate_embed_token", gerador):
            return tvs.item_embed(item.id, db_session, tv)

    def test_token_leva_o_custom_data_do_montador_e_nao_e_dividido(self, client, db_session, cena):
        _preparar(client, db_session, cena)
        tv, ana = _tv(db_session, cena)
        tv2, beto = _tv(db_session, cena, "beto_u")
        gerador = MagicMock(side_effect=lambda *a, **k: _token(k["custom_data"]))

        primeiro = self._embed(db_session, cena, tv, ana, gerador)
        segundo = self._embed(db_session, cena, tv2, beto, gerador)

        assert (primeiro.access_token, segundo.access_token) == (ALFA, BETA)
        assert gerador.call_args.kwargs["username"] == "bihoster-funcoes"

    @pytest.mark.parametrize("montador,funcao", [(None, None), ("caio_u", "Filtro"), ("ana_u", "Outra")])
    def test_item_sem_identidade_valida_nao_gera_token(self, client, db_session, cena, montador, funcao):
        _preparar(client, db_session, cena)
        tv, item = _tv(db_session, cena, montador, funcao)
        embed_router._embed_cache[(_rel(db_session, cena).collection_id, cena["rel1"]["id"], None)] = (
            tv_images.datetime.max.replace(tzinfo=tv_images.timezone.utc), "token sem filtro",
        )
        gerador = MagicMock()

        with pytest.raises(HTTPException) as erro:
            self._embed(db_session, cena, tv, item, gerador)

        assert erro.value.status_code == 403
        gerador.assert_not_called()


class TestCaminhosSemIdentidade:
    """Consultam o modelo com a Service Principal e sem customData: com filtro, nada e lido (mesmo sem funcao no Power BI)."""

    def test_chat_de_ia_nao_consulta_nem_com_esquema_em_cache(self, client, db_session, cena):
        relatorio = _rel(db_session, cena)
        conexao = MagicMock(id=relatorio.powerbi_connection_id)
        chave = chat_dataset._cache_key(conexao, relatorio)
        agora = tv_images.datetime.now(tv_images.timezone.utc) + timedelta(hours=1)
        chat_dataset._eligibility_cache[chave] = (agora, chat_dataset.Eligibility(True, None))
        chat_dataset._schema_cache[chave] = (agora, "esquema antigo")
        _preparar(client, db_session, cena)
        consulta = MagicMock()

        with patch.object(powerbi_core, "execute_dax_query_strict", consulta):
            assert chat_dataset.check_eligibility(conexao, relatorio).reason == chat_dataset.REASON_DATA_FILTER
            with pytest.raises(chat_dataset.ChatDataError):
                chat_dataset.get_dataset_schema(conexao, relatorio)
            with pytest.raises(chat_dataset.ChatDataError):
                chat_dataset.run_chat_query(conexao, relatorio, "EVALUATE VALUES(Empresa[Nome])")

        consulta.assert_not_called()

    def test_alerta_e_medidas_nao_consultam_e_o_valor_antigo_some(self, client, db_session, cena):
        relatorio = _rel(db_session, cena)
        alerta = ReportAlert(
            report_id=relatorio.id, created_by_id=cena["admin_u"].id, name="A", measure_name="Total", condition="above", threshold=1,
            last_value=1234.0, last_message="Valor 1234", check_interval_minutes=60, cooldown_hours=1, enabled=True,
        )
        alerta.recipients = ["admin@example.com"]
        db_session.add(alerta)
        db_session.commit()
        alerta_id = alerta.id
        _preparar(client, db_session, cena)
        base = f"/workspaces/{cena['workspace']['id']}/reports/{relatorio.id}"

        lista = client.get(f"{base}/alerts", headers=cena["admin"]).json()
        assert lista[0]["last_value"] is None and "1234" not in lista[0]["last_message"]

        consulta, medidas = MagicMock(), MagicMock()
        with patch.object(powerbi_core, "query_measure_value", consulta), patch.object(powerbi_core, "list_measures", medidas), \
                patch.object(powerbi_core, "get_report_details", return_value={"datasetId": "ds-1"}):
            alert_runner.check_alert(alerta_id, lambda: db_session)
            resposta = client.get(f"{base}/measures", headers=cena["admin"])

        assert resposta.status_code == 403
        consulta.assert_not_called()
        medidas.assert_not_called()
        guardado = db_session.get(ReportAlert, alerta_id)
        assert guardado.last_status == "error" and guardado.last_value is None

    def test_miniatura_nao_exporta_nem_guarda(self, client, db_session, cena, tmp_path):
        _preparar(client, db_session, cena)
        url = f"/workspaces/{cena['workspace']['id']}/reports/{cena['rel1']['id']}/thumbnail"

        with patch.object(report_delivery, "start_thumbnail_in_background") as iniciar:
            resposta = client.post(url, json={"page_name": "P1"}, headers=cena["admin"])

        assert resposta.status_code == 403
        iniciar.assert_not_called()

        # Filtro ligado com a exportacao em andamento: a imagem nao e escrita
        job = report_delivery.create_job(1)
        with patch.object(powerbi_core, "export_report", return_value=PNG), patch("app.core.database.SessionLocal", lambda: db_session):
            report_delivery.run_thumbnail_save(
                job, connection=MagicMock(), pbi_workspace_id="pbi-ws", pbi_report_id="r", page_name="P1",
                report_id=cena["rel1"]["id"], upload_dir=tmp_path, old_thumbnail_url=None,
            )

        assert job.status == "error" and list(tmp_path.glob("*.png")) == []

    def test_aquecimento_nao_gera_token(self, client, db_session, cena):
        _preparar(client, db_session, cena)
        relatorio = _rel(db_session, cena)
        gerador = MagicMock()

        with patch.object(powerbi_core, "generate_embed_token", gerador):
            p1, p2, _ = _pbi_com_rls()
            with p1, p2:
                assert embed_router.warm_report(MagicMock(), relatorio.collection_id, relatorio, timedelta(minutes=1)) is False
            embed_router._report_static_cache.clear()
            p1, p2, _ = _sem_identidade()
            with p1, p2, pytest.raises(powerbi_core.DataFilterBlocked):
                embed_router.warm_report(MagicMock(), relatorio.collection_id, relatorio, timedelta(minutes=1))

        gerador.assert_not_called()
        assert cache_warmup.warm_once  # o ciclo registra a falha por relatorio e segue

    def test_cadastro_com_modelo_trocado_nao_abre_o_modelo_filtrado(self, client, db_session, cena):
        _preparar(client, db_session, cena)
        relatorio = db_session.get(Report, cena["rel2"]["id"])  # cadastrado como ds-2
        gerador = MagicMock()

        with patch.object(powerbi_core, "get_report_details", return_value={"embedUrl": "u", "datasetId": "DS-1"}), \
                patch.object(powerbi_core, "dataset_requires_effective_identity", return_value=False), \
                patch.object(powerbi_core, "generate_embed_token", gerador), pytest.raises(powerbi_core.DataFilterBlocked):
            embed_router._generate_embed_config(MagicMock(), relatorio.collection_id, relatorio, "ana@example.com")

        gerador.assert_not_called()
