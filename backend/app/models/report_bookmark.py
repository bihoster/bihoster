from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Index, Integer, String, Text, func, text

from app.core.database import Base


class ReportBookmark(Base):
    """Indicador pessoal: a visao de um relatorio (filtros, segmentacoes, pagina) que a pessoa salvou para voltar a ela.
    E so dela: ninguem mais le, nem o administrador. `state` e o texto opaco que o Power BI devolve na captura.
    Tabela nova, entao o create_all() cria sozinho."""

    __tablename__ = "report_bookmarks"
    __table_args__ = (
        Index("ix_report_bookmarks_user_report", "user_id", "report_id"),
        # Um so padrao por pessoa por relatorio, garantido pelo banco mesmo com pedidos simultaneos
        Index(
            "uq_report_bookmarks_default",
            "user_id",
            "report_id",
            unique=True,
            sqlite_where=text("is_default"),
            postgresql_where=text("is_default"),
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    report_id = Column(Integer, ForeignKey("reports.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(60), nullable=False)
    state = Column(Text, nullable=False)
    is_default = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
