"""Trava de data estranha, quase sempre um ano digitado errado. Só confere a data nova ou
alterada: registro antigo fora do limite continua editável. A carga do sistema antigo não
passa por aqui. A tela usa os mesmos limites, em `shared/util/limites-data.ts`."""

from calendar import monthrange
from datetime import date, datetime, timedelta, timezone

# Horário de Brasília, fixo desde o fim do horário de verão (2019).
FUSO_LOCAL = timezone(timedelta(hours=-3))

MESES = 12
IDADE_MAXIMA = 120
# Data gravada com ano como 0002 não serve de referência.
_MAIS_ANTIGA = date(1900, 1, 1)


class DataForaDoLimite(Exception):
    """Vira 422 em `main.py`, com esta mensagem."""


def hoje() -> date:
    """O dia na instituição: à noite, em UTC já é o dia seguinte."""
    return datetime.now(FUSO_LOCAL).date()


def somar_meses(data: date, meses: int) -> date:
    """Mantém o dia; se o mês não o tiver, usa o último (29/02 → 28/02)."""
    ano, mes = divmod(data.year * 12 + data.month - 1 + meses, 12)
    return date(ano, mes + 1, min(data.day, monthrange(ano, mes + 1)[1]))


def minuto(valor: datetime) -> datetime:
    """Como a tela mostra: hora local, sem segundos."""
    if valor.tzinfo is not None:
        valor = valor.astimezone(FUSO_LOCAL).replace(tzinfo=None)
    return valor.replace(second=0, microsecond=0)


def _comparavel(valor: date | None) -> date | None:
    return minuto(valor) if isinstance(valor, datetime) else valor


def _dia(valor: date) -> date:
    return minuto(valor).date() if isinstance(valor, datetime) else valor


def mudou(valor: date | None, atual: date | None) -> bool:
    return _comparavel(valor) != _comparavel(atual)


def um_ano_antes(*referencias: date | None) -> date:
    """Um ano antes de hoje ou da mais antiga das outras datas informadas."""
    antiga = min([hoje(), *(_dia(r) for r in referencias if r)])
    return somar_meses(max(antiga, _MAIS_ANTIGA), -MESES)


def um_ano_depois() -> date:
    return somar_meses(hoje(), MESES)


def entre(campo: str, valor: date, de: date, ate: date) -> None:
    """`campo` completa a frase "Confira a data de ..."."""
    if not _dia(de) <= _dia(valor) <= ate:
        raise DataForaDoLimite(
            f"Confira a data de {campo}: use de {_dia(de):%d/%m/%Y} a {ate:%d/%m/%Y}"
        )


def conferir_passada(
    campo: str, valor: date | None, atual: date | None = None, *referencias: date | None
) -> None:
    """Do último ano até hoje. Para corrigir um registro antigo, o ano conta a partir da data
    que ele já tem."""
    if valor and mudou(valor, atual):
        entre(campo, valor, um_ano_antes(atual, *referencias), hoje())


def conferir_nascimento(valor: date | None, atual: date | None = None) -> None:
    if valor and mudou(valor, atual):
        entre("nascimento", valor, somar_meses(hoje(), -12 * IDADE_MAXIMA), hoje())


def conferir_ordem(saida: datetime, entrada: datetime) -> None:
    if minuto(saida) < minuto(entrada):
        raise DataForaDoLimite("A saída não pode ser antes da entrada")


def conferir_saida(saida: datetime, entrada: datetime) -> None:
    conferir_ordem(saida, entrada)
    # Entrada gravada no futuro não pode deixar o intervalo ao contrário.
    entre("saída", saida, min(_dia(entrada), hoje()), hoje())
