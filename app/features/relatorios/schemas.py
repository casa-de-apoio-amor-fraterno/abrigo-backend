import enum
from datetime import date
from typing import Literal, Self

from pydantic import BaseModel, model_validator


class PeriodoRelatorio(str, enum.Enum):
    """Janela de tempo pra filtrar relatórios que têm um campo de data
    relevante (Pessoas: data de cadastro; Estadias: data de entrada;
    Empréstimos: data do empréstimo) — Materiais não tem campo de data no
    legado, por isso não aceita esse filtro (ver `service.py`)."""

    SEMANAL = "semanal"
    QUINZENAL = "quinzenal"
    MENSAL = "mensal"
    SEMESTRAL = "semestral"
    ANUAL = "anual"


class FiltroSituacaoEstadia(str, enum.Enum):
    TODOS = "todos"
    EM_ACOMPANHAMENTO = "em_acompanhamento"


class FiltroSituacaoEmprestimo(str, enum.Enum):
    TODOS = "todos"
    # Item ainda com o beneficiário (situação diferente de "Devolvido") —
    # não confundir com "Vencidos", que é um subconjunto disso (só os que
    # já passaram da data de devolução prevista).
    ALUGADOS = "alugados"
    VENCIDOS = "vencidos"


class RelatorioResumoItem(BaseModel):
    rotulo: str
    valor: str


class RelatorioGraficoPonto(BaseModel):
    rotulo: str
    valor: int


class RelatorioGrafico(BaseModel):
    """`periodo`: um ponto por dia ou mês, inclusive os sem movimento.
    `partes`: divisão do total de hoje."""

    titulo: str
    forma: Literal["periodo", "partes"]
    pontos: list[RelatorioGraficoPonto]


class RelatorioResumoResponse(BaseModel):
    itens: list[RelatorioResumoItem]
    # Nulo quando não há nada para desenhar.
    grafico: RelatorioGrafico | None = None


class FiltroTotais(BaseModel):
    de: date
    ate: date

    @model_validator(mode="after")
    def _periodo(self) -> Self:
        if not (2000 <= self.de.year <= 2100 and 2000 <= self.ate.year <= 2100):
            raise ValueError("Confira o ano das datas")
        if self.de > self.ate:
            raise ValueError("A data inicial precisa vir antes da final")
        return self


# Formato que o CAAF espera de qualquer setor. Só números: nada de nome, saúde
# ou situação social de quem foi atendido.
class TotaisNumero(BaseModel):
    rotulo: str
    tipo: Literal["numero"] = "numero"
    valor: int


class TotaisColuna(BaseModel):
    rotulo: str
    tipo: Literal["texto", "numero"]


class TotaisTabela(BaseModel):
    titulo: str
    colunas: list[TotaisColuna]
    linhas: list[list[str | int]]
    total: list[str | int]


class TotaisResponse(BaseModel):
    numeros: list[TotaisNumero]
    tabelas: list[TotaisTabela]
