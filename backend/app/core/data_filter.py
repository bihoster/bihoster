"""Filtro de dados por grupo e pessoa: o portal manda os valores permitidos em `customData` e uma funcao do modelo semantico
os le com CUSTOMDATA().

Formato: `|campo:valor|campo:valor|`; "todos os valores" de um campo = `|campo:*|`.

Regras:
- Os valores de uma pessoa sao a soma dos grupos dela com os dela. Sem nenhum valor num campo, nem dela nem de grupo,
  ela ve tudo daquele campo (decisao de 2026-12-30: o filtro limita so quem foi configurado).
- O resto e falha fechada: configuracao invalida, valor invalido ou modelo sem exigencia de identidade negam.
- Acima de MAX_CUSTOM_DATA caracteres o relatorio nao abre: nunca truncar.
- O filtro vale pelo id do modelo no Power BI (GUID), em qualquer conta ou workspace em que um relatorio o cite.
- Exclusivo com o mapeamento de funcoes (dataset_role_grants): as funcoes do Power BI somam e abririam mais."""

import json
import re
import unicodedata
from pathlib import Path

from sqlalchemy import func
from sqlalchemy.orm import Session, object_session

from app.core import database, powerbi
from app.models.catalog_sync import DatasetFilterSettings, DatasetFilterValue, DatasetRoleGrant, PbiDataset
from app.models.report import Report
from app.models.workspace import GroupMember

ALL_VALUES = "*"
MAX_CUSTOM_DATA = 1000
MAX_FIELDS = 10
MAX_VALUE_LENGTH = 200
MAX_LABEL_LENGTH = 80
_KEY_RE = re.compile(r"[a-z][a-z0-9_]{0,39}")
# Onde ficam as miniaturas, servidas em /static (publico)
THUMBNAIL_DIR = Path(__file__).resolve().parent.parent.parent / "static" / "uploads"


class DataFilterError(Exception):
    """A pessoa nao pode abrir um modelo com filtro. A mensagem e para a tela e nunca leva valores."""


def _has_control(text: str) -> bool:
    # Categorias "C": controle, formatacao invisivel, substitutos, uso privado e nao atribuidos
    return any(unicodedata.category(ch).startswith("C") for ch in text)


def clean_key(value: str) -> str:
    key = (value or "").strip()
    if not _KEY_RE.fullmatch(key):
        raise ValueError("Chave de campo invalida: use letras minusculas sem acento, numeros e _, comecando por letra")
    return key


def clean_label(value: str) -> str:
    label = (value or "").strip()
    if not label or len(label) > MAX_LABEL_LENGTH or _has_control(label):
        raise ValueError("Rotulo de campo invalido")
    return label


def clean_label_long(value: str) -> str:
    """Nome de tabela ou coluna do modelo."""
    text = value or ""
    if not text.strip() or len(text) > MAX_VALUE_LENGTH or _has_control(text):
        raise ValueError("Nome de tabela ou coluna invalido")
    return text


def clean_value(value: str) -> str:
    text = (value or "").strip()
    if not text:
        raise ValueError("Valor vazio nao e permitido")
    if len(text) > MAX_VALUE_LENGTH:
        raise ValueError("Valor longo demais")
    if "|" in text or "*" in text or _has_control(text):
        raise ValueError("O valor nao pode ter |, * nem caractere de controle (para liberar tudo use 'todos os valores')")
    return text


def _same_model_ids(db: Session, pbi_dataset_id: str):
    return db.query(PbiDataset.id).filter(func.lower(PbiDataset.pbi_dataset_id) == pbi_dataset_id.strip().lower())


def settings_for_model(db: Session, pbi_dataset_id: str | None) -> list[DatasetFilterSettings]:
    """O filtro do modelo (GUID do Power BI). Mais de um so acontece por erro, e quem chama deve negar."""
    if not pbi_dataset_id:
        return []
    return db.query(DatasetFilterSettings).filter(DatasetFilterSettings.dataset_id.in_(_same_model_ids(db, pbi_dataset_id))).all()


def has_filter(db: Session, report: Report) -> bool:
    return bool(settings_for_model(db, report.pbi_dataset_id))


def report_is_filtered(report) -> bool:
    """Para quem nao recebe a sessao do banco. Relatorio solto da sessao (outra thread) abre uma so para esta consulta.
    O que nao e um Report (duble de teste) nao tem como citar um modelo cadastrado."""
    if not isinstance(report, Report):
        return False
    db = object_session(report)
    if db is not None:
        return has_filter(db, report)
    db = database.SessionLocal()
    try:
        return has_filter(db, report)
    finally:
        db.close()


def is_active(db: Session, pbi_dataset_id: str | None) -> bool:
    """O filtro ja valeu alguma vez: a funcao foi vista publicada. A partir dai, sumir a funcao bloqueia o relatorio."""
    settings = settings_for_model(db, pbi_dataset_id)
    if any(s.active for s in settings):
        return True
    ids = [s.dataset_id for s in settings] or [-1]
    return db.query(PbiDataset.id).filter(PbiDataset.id.in_(ids), PbiDataset.is_effective_identity_required.is_(True)).first() is not None


def _with_session(report, work):
    db = object_session(report)
    if db is not None:
        return work(db)
    db = database.SessionLocal()
    try:
        return work(db)
    finally:
        db.close()


def report_filter_is_active(report) -> bool:
    return _with_session(report, lambda db: is_active(db, report.pbi_dataset_id))


def mark_active(db: Session, pbi_dataset_id: str | None) -> None:
    pending = [s for s in settings_for_model(db, pbi_dataset_id) if not s.active]
    for settings in pending:
        settings.active = True
    if pending:
        db.commit()


def mark_report_active(report) -> None:
    _with_session(report, lambda db: mark_active(db, report.pbi_dataset_id))


def has_role_grants(db: Session, pbi_dataset_id: str) -> bool:
    return db.query(DatasetRoleGrant.id).filter(DatasetRoleGrant.dataset_id.in_(_same_model_ids(db, pbi_dataset_id))).first() is not None


def reports_of_model(db: Session, pbi_dataset_id: str) -> list[Report]:
    return db.query(Report).filter(func.lower(Report.pbi_dataset_id) == pbi_dataset_id.strip().lower()).all()


def drop_thumbnails(db: Session, reports: list[Report]) -> int:
    """Apaga a miniatura (arquivo e endereco) dos relatorios que passaram a ter filtro: ela foi exportada sem identidade e
    mostra o modelo inteiro. Vale tambem para os outros cadastros do mesmo relatorio do Power BI, que usam o mesmo modelo.
    Nao faz commit. Se o arquivo nao puder ser apagado, o erro sobe e quem chama nao grava (falha fechada)."""
    db.flush()
    targets = {r.id: r for r in reports if has_filter(db, r)}
    same = {r.pbi_report_id.lower() for r in targets.values() if r.pbi_report_id}
    if same:
        for row in db.query(Report).filter(func.lower(Report.pbi_report_id).in_(same)).all():
            targets[row.id] = row
    removed = 0
    for report in targets.values():
        if not report.thumbnail_url:
            continue
        (THUMBNAIL_DIR / report.thumbnail_url.rsplit("/", 1)[-1]).unlink(missing_ok=True)
        report.thumbnail_url = None
        removed += 1
    return removed


def thumbnail_blocked(db: Session, connection, report: Report) -> bool:
    """A miniatura e exportada sem identidade. O cadastro pode estar sem o modelo ou com o modelo errado, entao, havendo
    algum filtro no portal, o modelo de verdade e perguntado ao Power BI. Sem resposta, bloqueia."""
    if has_filter(db, report):
        return True
    if db.query(DatasetFilterSettings.id).first() is None:
        return False
    try:
        dataset_id = powerbi.get_report_details(connection, report.pbi_workspace_id, report.pbi_report_id).get("datasetId")
    except powerbi.PowerBIError:
        return True
    return not dataset_id or bool(settings_for_model(db, dataset_id))


def fields_of(settings: DatasetFilterSettings) -> list[dict]:
    try:
        fields = []
        for f in json.loads(settings.fields_json):
            field = {"key": clean_key(f["key"]), "label": str(f["label"])}
            if f.get("table") and f.get("column"):
                field["table"], field["column"] = str(f["table"]), str(f["column"])
            fields.append(field)
    except (ValueError, TypeError, KeyError, AttributeError):
        fields = []
    if not fields:
        raise DataFilterError("O filtro de dados deste relatório está com a configuração inválida.")
    return fields


def build_custom_data(fields: list[dict], rows: list[DatasetFilterValue]) -> str:
    """O customData a partir das linhas (dos grupos da pessoa e dela). Campo sem linha nenhuma sai liberado. Levanta
    DataFilterError se houver valor invalido no banco ou se passar do limite."""
    parts: list[str] = []
    for field in fields:
        key = field["key"]
        mine = [row for row in rows if row.field_key == key]
        if not mine or any(row.all_values for row in mine):
            parts.append(f"{key}:{ALL_VALUES}")
            continue
        try:
            values = sorted({clean_value(row.value) for row in mine})
        except ValueError:
            raise DataFilterError("Há um valor inválido no Filtro de dados deste relatório.") from None
        parts.extend(f"{key}:{value}" for value in values)
    custom_data = "|" + "|".join(parts) + "|"
    # Conta como o Power BI (UTF-16), para nunca passar do limite do outro lado
    if len(custom_data.encode("utf-16-le")) // 2 > MAX_CUSTOM_DATA:
        raise DataFilterError(
            f"Os valores liberados passam do limite de {MAX_CUSTOM_DATA} caracteres. Peça a quem cuida dos acessos para reduzir."
        )
    return custom_data


def custom_data_for_user(db: Session, user_id: int, settings: DatasetFilterSettings) -> str:
    my_groups = db.query(GroupMember.group_id).filter(GroupMember.user_id == user_id)
    rows = (
        db.query(DatasetFilterValue)
        .filter(
            DatasetFilterValue.dataset_id == settings.dataset_id,
            (DatasetFilterValue.user_id == user_id) | (DatasetFilterValue.group_id.in_(my_groups)),
        )
        .all()
    )
    return build_custom_data(fields_of(settings), rows)


def dax_table(name: str) -> str:
    return "'" + name.replace("'", "''") + "'"


def dax_column(table: str, column: str) -> str:
    return dax_table(table) + "[" + column.replace("]", "]]") + "]"


def _condition(key: str, reference: str) -> str:
    """CONTAINSSTRINGEXACT sempre: CONTAINSSTRING trata * e ? como curinga e liberaria tudo."""
    return f'CONTAINSSTRINGEXACT(d, "|{key}:*|") || CONTAINSSTRINGEXACT(d, "|{key}:" & {reference} & "|")'


def suggested_dax(key: str, table: str | None = None, column: str | None = None) -> str:
    """O DAX da funcao para a tabela filtrada por este campo. Sem tabela e coluna (campo antigo), o nome e um exemplo."""
    reference = dax_column(table, column) if table and column else f"{key[0].upper() + key[1:]}[Nome]"
    return f"VAR d = CUSTOMDATA()\nRETURN {_condition(key, reference)}"


def table_dax(fields: list[dict]) -> list[dict]:
    """Um DAX por tabela do modelo: campos da mesma tabela entram juntos, ligados por && (o || fica so dentro do campo)."""
    by_table: dict[str, list[str]] = {}
    for field in fields:
        if field.get("table") and field.get("column"):
            by_table.setdefault(field["table"], []).append("(" + _condition(field["key"], dax_column(field["table"], field["column"])) + ")")
    return [{"table": table, "dax": "VAR d = CUSTOMDATA()\nRETURN\n    " + "\n    && ".join(parts)} for table, parts in by_table.items()]
