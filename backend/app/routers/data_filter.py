"""Configuracao do filtro de dados (customData) de cada modelo semantico: a funcao, os campos e os valores de cada grupo e
pessoa. So de quem tem `modelo.seguranca`. Ver core/data_filter.py para as regras."""

import json
import re
from typing import Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy.orm import Session

from app.core import chat_dataset, data_filter, dataset_security, powerbi, report_layout
from app.core.access_deps import require_dataset_permission
from app.core.access_engine import effective_access
from app.core.audit import log_action
from app.core.database import get_db
from app.core.rate_limit import limiter
from app.models.catalog_sync import DatasetFilterColumn, DatasetFilterSettings, DatasetFilterValue, PbiDataset
from app.models.powerbi_connection import PowerBIConnection
from app.models.user import User
from app.models.workspace import Group
from app.routers import powerbi as embed_router

router = APIRouter(prefix="/catalog/datasets/{dataset_id}/data-filter", tags=["data-filter"])

MAX_VALUE_ROWS = 5000


class FieldIn(BaseModel):
    key: str
    label: str
    # Tabela e coluna do modelo, quando o campo foi escolhido na lista
    table: Optional[str] = None
    column: Optional[str] = None

    @field_validator("table", "column")
    @classmethod
    def name_valid(cls, value: Optional[str]) -> Optional[str]:
        return None if value is None else data_filter.clean_label_long(value)

    @field_validator("key")
    @classmethod
    def key_valid(cls, value: str) -> str:
        return data_filter.clean_key(value)

    @field_validator("label")
    @classmethod
    def label_valid(cls, value: str) -> str:
        return data_filter.clean_label(value)


class ValueIn(BaseModel):
    group_id: Optional[int] = None
    user_id: Optional[int] = None
    field_key: str
    value: Optional[str] = None
    all_values: bool = False

    @model_validator(mode="after")
    def coherent(self):
        if (self.group_id is None) == (self.user_id is None):
            raise ValueError("Informe um grupo ou uma pessoa, so um dos dois")
        if self.all_values:
            if self.value is not None:
                raise ValueError("Com 'todos os valores' nao se informa um valor")
        else:
            self.value = data_filter.clean_value(self.value)
        return self


class DataFilterIn(BaseModel):
    role_name: str
    fields: list[FieldIn] = Field(min_length=1, max_length=data_filter.MAX_FIELDS)
    values: list[ValueIn] = Field(default_factory=list, max_length=MAX_VALUE_ROWS)

    @field_validator("role_name")
    @classmethod
    def role_valid(cls, value: str) -> str:
        return dataset_security.clean_role(value)

    @model_validator(mode="after")
    def keys_match(self):
        keys = [f.key for f in self.fields]
        if len(set(keys)) != len(keys):
            raise ValueError("Ha campos com a mesma chave")
        if any(v.field_key not in keys for v in self.values):
            raise ValueError("Ha valor de um campo que nao esta configurado")
        return self


class FieldOut(BaseModel):
    key: str
    label: str
    dax: str
    table: Optional[str] = None
    column: Optional[str] = None


class TableDax(BaseModel):
    table: str
    dax: str


class ValueOut(BaseModel):
    group_id: Optional[int] = None
    user_id: Optional[int] = None
    subject_name: str
    subject_email: Optional[str] = None
    field_key: str
    value: Optional[str] = None
    all_values: bool


class DataFilterOut(BaseModel):
    dataset_id: int
    name: str
    enabled: bool
    role_name: Optional[str] = None
    fields: list[FieldOut]
    table_dax: list[TableDax] = Field(default_factory=list)
    values: list[ValueOut]
    requires_identity: Optional[bool] = None
    active: bool = False
    reports_count: int
    # O modelo ja tem funcoes mapeadas: nao da para ligar o filtro sem tira-las
    has_role_mapping: bool
    # O mesmo modelo do Power BI ja tem filtro configurado em outro cadastro dele (id): configure por la
    configured_on_dataset_id: Optional[int] = None
    # Miniaturas apagadas ao gravar (mostravam o modelo inteiro)
    thumbnails_removed: int = 0


class BlockedPersonOut(BaseModel):
    user_id: int
    name: str
    email: str
    reason: str


def _dataset_or_404(db: Session, dataset_id: int) -> PbiDataset:
    dataset = db.get(PbiDataset, dataset_id)
    if dataset is None:
        raise HTTPException(status_code=404, detail="Modelo semantico nao encontrado")
    return dataset


def _own_settings(db: Session, dataset: PbiDataset) -> Optional[DatasetFilterSettings]:
    return db.query(DatasetFilterSettings).filter(DatasetFilterSettings.dataset_id == dataset.id).first()


def _out(db: Session, dataset: PbiDataset) -> DataFilterOut:
    settings = _own_settings(db, dataset)
    fields = data_filter.fields_of(settings) if settings else []
    rows = db.query(DatasetFilterValue).filter(DatasetFilterValue.dataset_id == dataset.id).order_by(DatasetFilterValue.id).all()
    groups = {g.id: g for g in db.query(Group).filter(Group.id.in_([r.group_id for r in rows if r.group_id] or [-1])).all()}
    users = {u.id: u for u in db.query(User).filter(User.id.in_([r.user_id for r in rows if r.user_id] or [-1])).all()}
    values = []
    for row in rows:
        subject = groups.get(row.group_id) if row.group_id is not None else users.get(row.user_id)
        if subject is None:
            continue
        values.append(ValueOut(
            group_id=row.group_id, user_id=row.user_id, subject_name=subject.name,
            subject_email=subject.email if row.user_id is not None else None,
            field_key=row.field_key, value=row.value, all_values=row.all_values,
        ))
    elsewhere = [s.dataset_id for s in data_filter.settings_for_model(db, dataset.pbi_dataset_id) if s.dataset_id != dataset.id]
    return DataFilterOut(
        dataset_id=dataset.id,
        name=dataset.name,
        enabled=settings is not None,
        role_name=settings.role_name if settings else None,
        fields=[
            FieldOut(
                key=f["key"], label=f["label"], table=f.get("table"), column=f.get("column"),
                dax=data_filter.suggested_dax(f["key"], f.get("table"), f.get("column")),
            )
            for f in fields
        ],
        table_dax=data_filter.table_dax(fields),
        values=values,
        requires_identity=dataset.is_effective_identity_required,
        active=settings is not None and data_filter.is_active(db, dataset.pbi_dataset_id),
        reports_count=len(data_filter.reports_of_model(db, dataset.pbi_dataset_id)),
        has_role_mapping=data_filter.has_role_grants(db, dataset.pbi_dataset_id),
        configured_on_dataset_id=elsewhere[0] if elsewhere else None,
    )


def _drop_cached_tokens(db: Session, dataset: PbiDataset) -> None:
    for report in data_filter.reports_of_model(db, dataset.pbi_dataset_id):
        embed_router.invalidate_embed_cache(report.collection_id, report.id)


@router.get("", response_model=DataFilterOut)
def get_data_filter(dataset_id: int, db: Session = Depends(get_db), _: User = Depends(require_dataset_permission("modelo.seguranca"))):
    return _out(db, _dataset_or_404(db, dataset_id))


@router.post("/check", response_model=DataFilterOut)
def check_data_filter(dataset_id: int, db: Session = Depends(get_db), _: User = Depends(require_dataset_permission("modelo.seguranca"))):
    """Pergunta ao Power BI se a funcao ja foi publicada; se foi, o filtro passa a valer."""
    dataset = _dataset_or_404(db, dataset_id)
    source = _model_source(db, dataset)
    if _own_settings(db, dataset) and source:
        connection, pbi_workspace_id = source[0], source[1].pbi_workspace_id
        if powerbi.dataset_requires_effective_identity(connection, pbi_workspace_id, dataset.pbi_dataset_id):
            data_filter.mark_active(db, dataset.pbi_dataset_id)
            _drop_cached_tokens(db, dataset)
    return _out(db, dataset)


@router.put("", response_model=DataFilterOut)
def put_data_filter(
    dataset_id: int,
    data: DataFilterIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_dataset_permission("modelo.seguranca")),
):
    """Liga o filtro ou troca a configuracao inteira (funcao, campos e valores)."""
    dataset = _dataset_or_404(db, dataset_id)
    if data_filter.has_role_grants(db, dataset.pbi_dataset_id):
        raise HTTPException(status_code=409, detail="Este modelo tem funções mapeadas. Tire o mapeamento antes de ligar o filtro de dados.")
    if any(s.dataset_id != dataset.id for s in data_filter.settings_for_model(db, dataset.pbi_dataset_id)):
        raise HTTPException(status_code=409, detail="Este modelo já tem filtro de dados em outro cadastro dele.")
    group_ids = {v.group_id for v in data.values if v.group_id is not None}
    user_ids = {v.user_id for v in data.values if v.user_id is not None}
    if group_ids and db.query(Group).filter(Group.id.in_(group_ids)).count() != len(group_ids):
        raise HTTPException(status_code=404, detail="Grupo nao encontrado")
    if user_ids and db.query(User).filter(User.id.in_(user_ids)).count() != len(user_ids):
        raise HTTPException(status_code=404, detail="Pessoa nao encontrada")

    settings = _own_settings(db, dataset)
    action = "update" if settings else "create"
    if settings is None:
        settings = DatasetFilterSettings(dataset_id=dataset.id)
        db.add(settings)
    settings.role_name = data.role_name
    settings.fields_json = json.dumps([f.model_dump(exclude_none=True) for f in data.fields], ensure_ascii=False)
    db.query(DatasetFilterValue).filter(DatasetFilterValue.dataset_id == dataset.id).delete(synchronize_session=False)
    unique = list(dict.fromkeys((v.group_id, v.user_id, v.field_key, v.value, v.all_values) for v in data.values))
    for group_id, user_id, key, value, all_values in unique:
        db.add(DatasetFilterValue(dataset_id=dataset.id, group_id=group_id, user_id=user_id, field_key=key, value=value, all_values=all_values))
    removed = data_filter.drop_thumbnails(db, data_filter.reports_of_model(db, dataset.pbi_dataset_id))
    db.commit()
    if data_filter.is_active(db, dataset.pbi_dataset_id):  # modelo que ja exigia identidade: fica gravado
        data_filter.mark_active(db, dataset.pbi_dataset_id)

    _drop_cached_tokens(db, dataset)
    log_action(  # nunca os valores
        db, action=action, entity="dataset_data_filter", user_id=current_user.id, entity_id=str(dataset.id),
        details=f"{dataset.name}: {len(data.fields)} campo(s), {len(unique)} linha(s) de valores",
    )
    out = _out(db, dataset)
    out.thumbnails_removed = removed
    return out


@router.delete("", status_code=204)
def delete_data_filter(
    dataset_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_dataset_permission("modelo.seguranca")),
):
    """Desliga o filtro e apaga os valores."""
    dataset = _dataset_or_404(db, dataset_id)
    db.query(DatasetFilterValue).filter(DatasetFilterValue.dataset_id == dataset.id).delete(synchronize_session=False)
    removed = db.query(DatasetFilterSettings).filter(DatasetFilterSettings.dataset_id == dataset.id).delete(synchronize_session=False)
    db.commit()
    _drop_cached_tokens(db, dataset)
    if removed:
        log_action(db, action="delete", entity="dataset_data_filter", user_id=current_user.id, entity_id=str(dataset.id), details=dataset.name)


@router.get("/blocked", response_model=list[BlockedPersonOut])
def blocked_people(dataset_id: int, db: Session = Depends(get_db), _: User = Depends(require_dataset_permission("modelo.seguranca"))):
    """Quem ve algum relatorio do modelo mas ficaria sem abrir por causa do filtro, e o motivo."""
    dataset = _dataset_or_404(db, dataset_id)
    settings = _own_settings(db, dataset)
    if settings is None:
        return []
    report_ids = [r.id for r in data_filter.reports_of_model(db, dataset.pbi_dataset_id)]
    blocked = []
    for user in db.query(User).order_by(User.name, User.id).all():
        access = effective_access(db, user.id)
        if not any(access.can_view_report(report_id) for report_id in report_ids):
            continue
        try:
            data_filter.custom_data_for_user(db, user.id, settings)
        except data_filter.DataFilterError as exc:
            blocked.append(BlockedPersonOut(user_id=user.id, name=user.name or user.email, email=user.email, reason=str(exc)))
    return blocked


# Listas para escolher o campo e os valores sem digitar

MAX_LIST_VALUES = 1000
_DATE_VALUE = re.compile(r"\d{4}-\d{2}-\d{2}T")
CANNOT_READ = (
    "O Power BI não deixou o portal ler este modelo. Isso acontece depois que a função de segurança é publicada: "
    "vale a lista guardada."
)


class ColumnOut(BaseModel):
    table: str
    column: str
    # Quantos valores a lista guardada tem (nulo = ainda nao carregada)
    saved: Optional[int] = None
    # Paginas que tem um segmentador (filtro na tela) desta coluna
    slicer_pages: list[str] = Field(default_factory=list)


class ColumnsOut(BaseModel):
    columns: list[ColumnOut]
    message: Optional[str] = None
    # Falso quando nao deu para ler as paginas dos relatorios
    slicers_read: bool = True


class ValuesIn(BaseModel):
    table: str = Field(min_length=1, max_length=data_filter.MAX_VALUE_LENGTH)
    column: str = Field(min_length=1, max_length=data_filter.MAX_VALUE_LENGTH)
    # Le o modelo de novo e junta com o que ja estava guardado
    reload: bool = False
    # Um valor novo para acrescentar a lista
    add: Optional[str] = None


class ValuesOut(BaseModel):
    values: list[str]
    truncated: bool = False
    message: Optional[str] = None


def _model_source(db: Session, dataset: PbiDataset):
    """Uma conta e um relatorio do modelo, para consultar o Power BI."""
    for report in data_filter.reports_of_model(db, dataset.pbi_dataset_id):
        connection = db.get(PowerBIConnection, report.powerbi_connection_id) if report.powerbi_connection_id else None
        if connection is not None and report.pbi_workspace_id:
            return connection, report
    return None


def _saved_columns(db: Session, dataset: PbiDataset) -> dict[tuple[str, str], DatasetFilterColumn]:
    rows = db.query(DatasetFilterColumn).filter(DatasetFilterColumn.dataset_id == dataset.id).all()
    return {(r.table_name, r.column_name): r for r in rows}


def _live_columns(db: Session, dataset: PbiDataset) -> Optional[list[tuple[str, str]]]:
    source = _model_source(db, dataset)
    if source is None:
        return None
    try:
        schema = chat_dataset._read_schema(*source)
    except (chat_dataset.ChatDataError, chat_dataset.DaxQueryError, powerbi.PowerBIError, httpx.HTTPError):
        return None
    return [(table.name, column.name) for table in schema.tables for column in table.columns]


MAX_REPORTS_FOR_SLICERS = 5


def _slicers(db: Session, dataset: PbiDataset) -> Optional[dict[tuple[str, str], list[str]]]:
    """(tabela, coluna) -> paginas com segmentador dela, somando os relatorios do modelo. None se nada pode ser lido."""
    found: dict[tuple[str, str], list[str]] = {}
    seen: set[tuple] = set()
    read = False
    for report in data_filter.reports_of_model(db, dataset.pbi_dataset_id):
        key = (report.pbi_workspace_id, report.pbi_report_id)
        connection = db.get(PowerBIConnection, report.powerbi_connection_id) if report.powerbi_connection_id else None
        if connection is None or not all(key) or key in seen:
            continue
        seen.add(key)
        if len(seen) > MAX_REPORTS_FOR_SLICERS:
            break
        slicers = report_layout.get_slicers(connection, *key)
        if slicers is None:
            continue
        read = True
        for slicer in slicers:
            pages = found.setdefault((slicer.table, slicer.column), [])
            if slicer.page not in pages:
                pages.append(slicer.page)
    return found if read else None


def _as_text(value) -> Optional[str]:
    """O valor como o DAX o transforma em texto. Data e numero quebrado nao entram: o formato nao bateria."""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, float):
        if not value.is_integer():
            return None
        value = int(value)
    if value is None:
        return None
    text = str(value)
    if _DATE_VALUE.match(text):
        return None
    try:
        return data_filter.clean_value(text)
    except ValueError:
        return None


@router.get("/columns", response_model=ColumnsOut)
@limiter.limit("20/minute")
def list_columns(
    request: Request,
    dataset_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_dataset_permission("modelo.seguranca")),
):
    """As colunas do modelo para a lista suspensa: as que o Power BI informa agora e as que ja tem lista guardada."""
    dataset = _dataset_or_404(db, dataset_id)
    saved = {key: len(json.loads(row.values_json)) for key, row in _saved_columns(db, dataset).items()}
    live = _live_columns(db, dataset)
    slicers = _slicers(db, dataset)
    on_pages = slicers or {}
    if live is not None:
        # Campo de segmentador que o modelo nao informa (nivel de hierarquia renomeado, coluna oculta) nao entra
        on_pages = {key: pages for key, pages in on_pages.items() if key in live}
    names = sorted(set(live or []) | set(saved) | set(on_pages), key=lambda pair: (pair[0].lower(), pair[1].lower()))
    return ColumnsOut(
        columns=[ColumnOut(table=t, column=c, saved=saved.get((t, c)), slicer_pages=on_pages.get((t, c), [])) for t, c in names],
        message=None if live is not None else CANNOT_READ,
        slicers_read=slicers is not None,
    )


@router.post("/values", response_model=ValuesOut)
@limiter.limit("30/minute")
def column_values(
    request: Request,
    dataset_id: int,
    data: ValuesIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_dataset_permission("modelo.seguranca")),
):
    """Os valores de uma coluna: a lista guardada, lida do modelo na primeira vez (ou ao atualizar), mais o que for
    acrescentado a mao."""
    dataset = _dataset_or_404(db, dataset_id)
    row = _saved_columns(db, dataset).get((data.table, data.column))
    values = set(json.loads(row.values_json)) if row else set()
    truncated, message = False, None
    added = None
    if data.add is not None:
        try:
            added = data_filter.clean_value(data.add)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None

    if row is None or data.reload:
        # So consulta coluna que o proprio modelo informou (ou que ja tinha lista): o nome vai para dentro do DAX
        live = _live_columns(db, dataset)
        if live is None:
            if row is None:
                raise HTTPException(status_code=409, detail=CANNOT_READ)
            message = CANNOT_READ
        else:
            if (data.table, data.column) not in live and row is None:
                raise HTTPException(status_code=404, detail="Coluna não encontrada no modelo")
            connection, report = _model_source(db, dataset)
            column = data_filter.dax_column(data.table, data.column)
            try:
                found = powerbi.execute_dax_query_strict(
                    connection, report.pbi_workspace_id, report.pbi_dataset_id,
                    f"EVALUATE TOPN({MAX_LIST_VALUES + 1}, DISTINCT({column}))",
                )
            except (chat_dataset.DaxQueryError, powerbi.PowerBIError, httpx.HTTPError):
                if row is None:
                    raise HTTPException(status_code=502, detail="Não foi possível ler os valores desta coluna.") from None
                message = CANNOT_READ
                found = []
            raw = [next(iter(item.values()), None) for item in found]
            truncated = len(raw) > MAX_LIST_VALUES
            texts = [_as_text(value) for value in raw[:MAX_LIST_VALUES]]
            if any(text is None and value not in (None, "") for text, value in zip(texts, raw)):
                message = "Alguns valores ficaram de fora (data, número quebrado ou com | ou *)."
            values.update(text for text in texts if text is not None)
            log_action(  # so o nome da coluna, nunca os valores
                db, action="update", entity="dataset_data_filter", user_id=current_user.id, entity_id=str(dataset.id),
                details=f"{dataset.name}: lista de {data.table}[{data.column}] lida do modelo",
            )
    if added is not None:
        values.add(added)

    ordered = sorted(values, key=str.lower)
    if row is None:
        row = DatasetFilterColumn(dataset_id=dataset.id, table_name=data.table, column_name=data.column, values_json="[]")
        db.add(row)
    row.values_json = json.dumps(ordered, ensure_ascii=False)
    db.commit()
    return ValuesOut(values=ordered, truncated=truncated, message=message)
