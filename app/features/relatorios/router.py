from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.features.auth.dependencies import usuario_atual
from app.features.relatorios import service, totais
from app.features.relatorios.schemas import (
    FiltroSituacaoEmprestimo,
    FiltroSituacaoEstadia,
    FiltroTotais,
    PeriodoRelatorio,
    RelatorioResumoResponse,
    TotaisResponse,
)

router = APIRouter(dependencies=[Depends(usuario_atual)])


@router.get("/pessoas/resumo", response_model=RelatorioResumoResponse)
def resumo_pessoas(
    periodo: PeriodoRelatorio = PeriodoRelatorio.MENSAL, db: Session = Depends(get_db)
) -> RelatorioResumoResponse:
    return RelatorioResumoResponse(itens=service.resumo_pessoas(db, periodo))


@router.get("/pessoas/pdf")
def relatorio_pessoas(
    periodo: PeriodoRelatorio = PeriodoRelatorio.MENSAL, db: Session = Depends(get_db)
) -> Response:
    return Response(content=service.gerar_pdf_pessoas(db, periodo), media_type="application/pdf")


@router.get("/estadias/resumo", response_model=RelatorioResumoResponse)
def resumo_estadias(
    periodo: PeriodoRelatorio = PeriodoRelatorio.MENSAL,
    situacao: FiltroSituacaoEstadia = FiltroSituacaoEstadia.TODOS,
    db: Session = Depends(get_db),
) -> RelatorioResumoResponse:
    return RelatorioResumoResponse(itens=service.resumo_estadias(db, periodo, situacao))


@router.get("/estadias/pdf")
def relatorio_estadias(
    periodo: PeriodoRelatorio = PeriodoRelatorio.MENSAL,
    situacao: FiltroSituacaoEstadia = FiltroSituacaoEstadia.TODOS,
    db: Session = Depends(get_db),
) -> Response:
    return Response(content=service.gerar_pdf_estadias(db, periodo, situacao), media_type="application/pdf")


@router.get("/materiais/resumo", response_model=RelatorioResumoResponse)
def resumo_materiais(db: Session = Depends(get_db)) -> RelatorioResumoResponse:
    return RelatorioResumoResponse(itens=service.resumo_materiais(db))


@router.get("/materiais/pdf")
def relatorio_materiais(db: Session = Depends(get_db)) -> Response:
    return Response(content=service.gerar_pdf_materiais(db), media_type="application/pdf")


@router.get("/historico-material/resumo", response_model=RelatorioResumoResponse)
def resumo_historico_material(id_material: int, db: Session = Depends(get_db)) -> RelatorioResumoResponse:
    try:
        return RelatorioResumoResponse(itens=service.resumo_historico_material(db, id_material))
    except service.MaterialNaoEncontrado as exc:
        raise HTTPException(status_code=404, detail="Material não encontrado") from exc


@router.get("/historico-material/pdf")
def relatorio_historico_material(id_material: int, db: Session = Depends(get_db)) -> Response:
    try:
        conteudo = service.gerar_pdf_historico_material(db, id_material)
    except service.MaterialNaoEncontrado as exc:
        raise HTTPException(status_code=404, detail="Material não encontrado") from exc
    return Response(content=conteudo, media_type="application/pdf")


@router.get("/emprestimos/resumo", response_model=RelatorioResumoResponse)
def resumo_emprestimos(
    periodo: PeriodoRelatorio = PeriodoRelatorio.MENSAL,
    situacao: FiltroSituacaoEmprestimo = FiltroSituacaoEmprestimo.TODOS,
    db: Session = Depends(get_db),
) -> RelatorioResumoResponse:
    return RelatorioResumoResponse(itens=service.resumo_emprestimos(db, periodo, situacao))


@router.get("/emprestimos/pdf")
def relatorio_emprestimos(
    periodo: PeriodoRelatorio = PeriodoRelatorio.MENSAL,
    situacao: FiltroSituacaoEmprestimo = FiltroSituacaoEmprestimo.TODOS,
    db: Session = Depends(get_db),
) -> Response:
    return Response(
        content=service.gerar_pdf_emprestimos(db, periodo, situacao), media_type="application/pdf"
    )


@router.get("/totais", response_model=TotaisResponse)
def totais_do_periodo(
    filtro: Annotated[FiltroTotais, Query()], db: Session = Depends(get_db)
) -> TotaisResponse:
    """Estadias e empréstimos do período, só em números. É o relatório do CAAF."""
    return totais.calcular(db, filtro.de, filtro.ate)
