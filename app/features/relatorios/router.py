from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.features.auth.dependencies import usuario_atual
from app.features.relatorios import graficos, service, totais
from app.features.relatorios.schemas import (
    FiltroSituacaoEmprestimo,
    FiltroSituacaoEstadia,
    FiltroTotais,
    PeriodoRelatorio,
    RelatorioResumoResponse,
    TotaisResponse,
)

router = APIRouter(dependencies=[Depends(usuario_atual)])


def janela_do_pedido(
    periodo: PeriodoRelatorio = PeriodoRelatorio.MENSAL,
    de: date | None = None,
    ate: date | None = None,
) -> service.Janela:
    """As datas, quando informadas, valem no lugar do período pronto."""
    if de is None and ate is None:
        return service.Janela.pronta(periodo)
    if de is None or ate is None:
        raise HTTPException(status_code=422, detail="Informe as duas datas")
    if not (2000 <= de.year <= 2100 and 2000 <= ate.year <= 2100):
        raise HTTPException(status_code=422, detail="Confira o ano das datas")
    if de > ate:
        raise HTTPException(status_code=422, detail="A data inicial precisa vir antes da final")
    return service.Janela.entre(de, ate)


JanelaPedida = Annotated[service.Janela, Depends(janela_do_pedido)]


@router.get("/pessoas/resumo", response_model=RelatorioResumoResponse)
def resumo_pessoas(janela: JanelaPedida, db: Session = Depends(get_db)) -> RelatorioResumoResponse:
    return RelatorioResumoResponse(
        itens=service.resumo_pessoas(db, janela), grafico=graficos.pessoas(db, janela)
    )


@router.get("/pessoas/pdf")
def relatorio_pessoas(janela: JanelaPedida, db: Session = Depends(get_db)) -> Response:
    return Response(content=service.gerar_pdf_pessoas(db, janela), media_type="application/pdf")


@router.get("/estadias/resumo", response_model=RelatorioResumoResponse)
def resumo_estadias(
    janela: JanelaPedida,
    situacao: FiltroSituacaoEstadia = FiltroSituacaoEstadia.TODOS,
    db: Session = Depends(get_db),
) -> RelatorioResumoResponse:
    return RelatorioResumoResponse(
        itens=service.resumo_estadias(db, janela, situacao),
        grafico=graficos.estadias(db, janela, situacao),
    )


@router.get("/estadias/pdf")
def relatorio_estadias(
    janela: JanelaPedida,
    situacao: FiltroSituacaoEstadia = FiltroSituacaoEstadia.TODOS,
    db: Session = Depends(get_db),
) -> Response:
    return Response(
        content=service.gerar_pdf_estadias(db, janela, situacao), media_type="application/pdf"
    )


@router.get("/materiais/resumo", response_model=RelatorioResumoResponse)
def resumo_materiais(db: Session = Depends(get_db)) -> RelatorioResumoResponse:
    return RelatorioResumoResponse(
        itens=service.resumo_materiais(db), grafico=graficos.materiais(db)
    )


@router.get("/materiais/pdf")
def relatorio_materiais(db: Session = Depends(get_db)) -> Response:
    return Response(content=service.gerar_pdf_materiais(db), media_type="application/pdf")


@router.get("/historico-material/resumo", response_model=RelatorioResumoResponse)
def resumo_historico_material(
    id_material: int, db: Session = Depends(get_db)
) -> RelatorioResumoResponse:
    try:
        return RelatorioResumoResponse(
            itens=service.resumo_historico_material(db, id_material),
            grafico=graficos.historico_material(db, id_material),
        )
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
    janela: JanelaPedida,
    situacao: FiltroSituacaoEmprestimo = FiltroSituacaoEmprestimo.TODOS,
    db: Session = Depends(get_db),
) -> RelatorioResumoResponse:
    return RelatorioResumoResponse(
        itens=service.resumo_emprestimos(db, janela, situacao),
        grafico=graficos.emprestimos(db, janela, situacao),
    )


@router.get("/emprestimos/pdf")
def relatorio_emprestimos(
    janela: JanelaPedida,
    situacao: FiltroSituacaoEmprestimo = FiltroSituacaoEmprestimo.TODOS,
    db: Session = Depends(get_db),
) -> Response:
    return Response(
        content=service.gerar_pdf_emprestimos(db, janela, situacao), media_type="application/pdf"
    )


@router.get("/totais", response_model=TotaisResponse)
def totais_do_periodo(
    filtro: Annotated[FiltroTotais, Query()], db: Session = Depends(get_db)
) -> TotaisResponse:
    """Estadias e empréstimos do período, só em números. É o relatório do CAAF."""
    return totais.calcular(db, filtro.de, filtro.ate)
