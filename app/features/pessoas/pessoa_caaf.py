"""Cadastro único de pessoas, que fica no CAAF. A chamada usa o token de quem está
logado, e o CAAF confere de novo o acesso dessa pessoa ao Abrigo.

Só nome e CPF saem daqui. Nenhum outro dado do atendido vai para o CAAF."""

from typing import Annotated

import httpx
from pydantic import BaseModel, Field, ValidationError

from app.core.config import settings
from app.features.auth.token import SETOR, CaafIndisponivel
from app.features.pessoas.models import TAMANHO_NOME

ESPERA_SALVAR_SEGUNDOS = 10
# Abrir uma ficha não pode ficar preso ao CAAF: sem resposta, vale a cópia local.
ESPERA_LER_SEGUNDOS = 3


class AcessoRecusado(Exception):
    def __init__(self, status: int) -> None:
        self.status = status


class NomeDiferente(Exception):
    """O CPF existe com outro nome: pode estar digitado errado."""


class DadosRecusados(Exception):
    pass


class PessoaCaaf(BaseModel):
    id: int
    nome: Annotated[str, Field(min_length=1, max_length=TAMANHO_NOME)]
    documento: Annotated[str, Field(max_length=11)] | None


def _chamar(
    metodo: str, caaf_id: int | None, token: str, espera: float, corpo: dict | None = None
) -> httpx.Response:
    caminho = f"/api/setores/{SETOR}/pessoas" + (f"/{caaf_id}" if caaf_id else "")
    try:
        return httpx.request(
            metodo,
            settings.api_caaf + caminho,
            headers={"Authorization": f"Bearer {token}"},
            json=corpo,
            timeout=espera,
            follow_redirects=False,  # o token não segue para outro endereço
        )
    except httpx.HTTPError as exc:
        raise CaafIndisponivel from exc


def _codigo(resposta: httpx.Response) -> str | None:
    if resposta.status_code != 409:
        return None
    try:
        return resposta.json().get("codigo")
    except (ValueError, AttributeError):
        return None


def salvar(
    caaf_id: int | None, nome: str, cpf: str | None, nome_conferido: bool, token: str
) -> PessoaCaaf:
    """Cadastra ou corrige. A resposta é o que vale: pode vir outro id e outro nome."""
    corpo = {"tipo": "fisica", "nome": nome, "documento": cpf, "nome_conferido": nome_conferido}
    metodo = "PUT" if caaf_id else "POST"
    resposta = _chamar(metodo, caaf_id, token, ESPERA_SALVAR_SEGUNDOS, corpo)
    # O CAAF já tem este CPF no Abrigo (uma tentativa que não terminou aqui, ou uma
    # ficha desativada). Cadastrar de novo devolve a pessoa certa.
    if caaf_id and (resposta.status_code == 404 or _codigo(resposta) == "documento_repetido"):
        resposta = _chamar("POST", None, token, ESPERA_SALVAR_SEGUNDOS, corpo)

    if resposta.status_code in (401, 403):
        raise AcessoRecusado(resposta.status_code)
    if resposta.status_code == 422:
        raise DadosRecusados
    if _codigo(resposta) == "nome_diferente":
        raise NomeDiferente
    if resposta.status_code != 200:
        raise CaafIndisponivel
    try:
        return PessoaCaaf.model_validate_json(resposta.content)
    except ValidationError:
        # Sem o erro original, que repete o nome e o CPF.
        raise CaafIndisponivel from None


def ler(caaf_id: int, token: str) -> PessoaCaaf | None:
    """`None` quando não deu para ler, por qualquer motivo."""
    try:
        resposta = _chamar("GET", caaf_id, token, ESPERA_LER_SEGUNDOS)
        if resposta.status_code != 200:
            return None
        return PessoaCaaf.model_validate_json(resposta.content)
    except (CaafIndisponivel, ValidationError):
        return None
