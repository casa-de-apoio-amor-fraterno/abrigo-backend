"""Totais de estadias e empréstimos entre duas datas, para o relatório do CAAF."""

from collections import Counter
from collections.abc import Iterable
from datetime import date, datetime, time, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.features.emprestimos.models import Emprestimo, EmprestimoItem
from app.features.estadias.models import Estadia, TipoPessoaEstadia
from app.features.relatorios.schemas import (
    TotaisColuna,
    TotaisNumero,
    TotaisResponse,
    TotaisTabela,
)

# Até este tamanho de período, uma linha por dia; acima, uma por mês.
MAXIMO_POR_DIA = 31


def _tabela(titulo: str, por_dia: bool, colunas: dict[str, Iterable[date]]) -> TotaisTabela:
    """Uma linha por dia (ou mês) em que algo aconteceu, uma coluna por assunto."""
    contagens = [
        Counter(d if por_dia else d.replace(day=1) for d in datas) for datas in colunas.values()
    ]
    formato = "%d/%m/%Y" if por_dia else "%m/%Y"
    return TotaisTabela(
        titulo=f"{titulo} por {'dia' if por_dia else 'mês'}",
        colunas=[
            TotaisColuna(rotulo="Dia" if por_dia else "Mês", tipo="texto"),
            *(TotaisColuna(rotulo=rotulo, tipo="numero") for rotulo in colunas),
        ],
        linhas=[
            [f"{periodo:{formato}}", *(c[periodo] for c in contagens)]
            for periodo in sorted(set().union(*contagens))
        ],
        total=["Total", *(c.total() for c in contagens)],
    )


def calcular(db: Session, de: date, ate: date) -> TotaisResponse:
    inicio, fim = (
        datetime.combine(de, time.min),
        datetime.combine(ate + timedelta(days=1), time.min),
    )

    # Sem filtrar `Estadia.ativo`: ele fica falso quando a estadia é encerrada.
    entradas = db.execute(
        select(Estadia.data_entrada, Estadia.tipo_pessoa, Estadia.id_pessoa).where(
            Estadia.data_entrada >= inicio, Estadia.data_entrada < fim
        )
    ).all()
    saidas = db.scalars(
        select(Estadia.data_saida).where(Estadia.data_saida >= inicio, Estadia.data_saida < fim)
    ).all()
    emprestimos = db.scalars(
        select(Emprestimo.data_emprestimo).where(
            Emprestimo.ativo.is_(True), Emprestimo.data_emprestimo.between(de, ate)
        )
    ).all()
    itens = db.scalar(
        select(func.count())
        .select_from(EmprestimoItem)
        .join(Emprestimo, EmprestimoItem.id_emprestimo == Emprestimo.id)
        .where(Emprestimo.ativo.is_(True), Emprestimo.data_emprestimo.between(de, ate))
    )
    devolucoes = db.scalars(
        select(Emprestimo.data_devolucao_efetiva).where(
            Emprestimo.ativo.is_(True), Emprestimo.data_devolucao_efetiva.between(de, ate)
        )
    ).all()

    pacientes = sum(1 for e in entradas if e.tipo_pessoa == TipoPessoaEstadia.PACIENTE)
    por_dia = (ate - de).days < MAXIMO_POR_DIA
    numeros = {
        "Estadias iniciadas": len(entradas),
        "Pessoas diferentes": len({e.id_pessoa for e in entradas}),
        "Estadias de pacientes": pacientes,
        "Estadias de acompanhantes": len(entradas) - pacientes,
        "Empréstimos": len(emprestimos),
        "Materiais emprestados": itens or 0,
    }
    return TotaisResponse(
        numeros=[TotaisNumero(rotulo=r, valor=v) for r, v in numeros.items()],
        tabelas=[
            _tabela(
                "Estadias",
                por_dia,
                {
                    "Entradas": [e.data_entrada.date() for e in entradas],
                    "Saídas": [s.date() for s in saidas],
                },
            ),
            _tabela("Empréstimos", por_dia, {"Emprestados": emprestimos, "Devolvidos": devolucoes}),
        ],
    )
