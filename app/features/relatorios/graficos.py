"""Gráfico de cada relatório da tela. Só quantidades, sem nome de ninguém."""

from collections import Counter
from collections.abc import Iterable
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.features.emprestimos.models import Emprestimo, EmprestimoItem
from app.features.estadias.models import Estadia
from app.features.materiais.models import Material
from app.features.pessoas.models import Pessoa
from app.features.relatorios import service
from app.features.relatorios.schemas import (
    FiltroSituacaoEmprestimo,
    FiltroSituacaoEstadia,
    RelatorioGrafico,
    RelatorioGraficoPonto,
)
from app.features.relatorios.totais import MAXIMO_POR_DIA


def _no_tempo(
    titulo: str, datas: Iterable[date], de: date | None = None, ate: date | None = None
) -> RelatorioGrafico | None:
    datas = list(datas)
    if not datas:
        return None
    de = de or min(datas)
    # Dias que ainda não chegaram não são dias sem movimento.
    ate = max(min(ate or date.today(), date.today()), max(datas))
    por_dia = (ate - de).days < MAXIMO_POR_DIA
    contagem = Counter(d if por_dia else d.replace(day=1) for d in datas)
    if por_dia:
        periodos = [de + timedelta(days=i) for i in range((ate - de).days + 1)]
    else:
        primeiro, ultimo = (d.year * 12 + d.month - 1 for d in (de, ate))
        periodos = [date(m // 12, m % 12 + 1, 1) for m in range(primeiro, ultimo + 1)]
    formato = "%d/%m/%Y" if por_dia else "%m/%Y"
    return RelatorioGrafico(
        titulo=f"{titulo} por {'dia' if por_dia else 'mês'}",
        forma="periodo",
        pontos=[
            RelatorioGraficoPonto(rotulo=f"{p:{formato}}", valor=contagem[p]) for p in periodos
        ],
    )


def pessoas(db: Session, janela: service.Janela) -> RelatorioGrafico | None:
    datas = db.scalars(
        select(Pessoa.data_cadastro).where(
            Pessoa.ativo.is_(True), *janela.criterios(Pessoa.data_cadastro)
        )
    )
    return _no_tempo("Novos cadastros", datas, janela.de, janela.ate)


def estadias(
    db: Session, janela: service.Janela, situacao: FiltroSituacaoEstadia
) -> RelatorioGrafico | None:
    entradas = db.scalars(
        select(Estadia.data_entrada).where(
            *janela.criterios_com_hora(Estadia.data_entrada),
            *service._criterios_situacao_estadia(situacao),
        )
    )
    return _no_tempo("Novas estadias", (e.date() for e in entradas), janela.de, janela.ate)


def emprestimos(
    db: Session, janela: service.Janela, situacao: FiltroSituacaoEmprestimo
) -> RelatorioGrafico | None:
    datas = db.scalars(
        select(Emprestimo.data_emprestimo)
        .join(EmprestimoItem, EmprestimoItem.id_emprestimo == Emprestimo.id)
        .where(
            *janela.criterios(Emprestimo.data_emprestimo),
            *service._criterios_situacao_emprestimo(situacao),
        )
    )
    return _no_tempo("Itens emprestados", datas, janela.de, janela.ate)


def historico_material(db: Session, id_material: int) -> RelatorioGrafico | None:
    registros = service._itens_historico_material(db, id_material)
    datas = [e.data_emprestimo for _, e, _ in registros if e.data_emprestimo]
    return _no_tempo("Empréstimos do item", datas)


def materiais(db: Session) -> RelatorioGrafico | None:
    quantidade = func.count()
    situacoes = db.execute(
        select(Material.situacao, quantidade)
        .where(Material.ativo.is_(True))
        .group_by(Material.situacao)
        .order_by(quantidade.desc(), Material.situacao)
    ).all()
    if not situacoes:
        return None
    return RelatorioGrafico(
        titulo="Materiais por situação",
        forma="partes",
        pontos=[RelatorioGraficoPonto(rotulo=s or "Sem situação", valor=n) for s, n in situacoes],
    )
