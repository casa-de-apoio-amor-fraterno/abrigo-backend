from datetime import date
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field
from pydantic_core import PydanticCustomError

from app.features.composicao_familiar.schemas import ComposicaoFamiliarCreate
from app.features.pessoas.models import TAMANHO_NUMERO_CONTATO
from app.shared.cpf import sem_pontuacao

CONTATO_OBRIGATORIO = "Informe ao menos um contato."


def _validar_numero(numero: str) -> str:
    # Sem isto, um número só com espaços contaria como contato.
    numero = numero.strip()
    if not numero:
        raise PydanticCustomError("numero_vazio", "Informe o número do contato.")
    if len(numero) > TAMANHO_NUMERO_CONTATO:
        raise PydanticCustomError(
            "numero_longo",
            f"O número do contato pode ter até {TAMANHO_NUMERO_CONTATO} caracteres.",
        )
    return numero


def _validar_cpf(cpf: str | None) -> str | None:
    cpf = sem_pontuacao(cpf)
    # Só o tamanho: cadastro antigo com CPF incompleto continua podendo ser salvo.
    if cpf and len(cpf) > 11:
        raise PydanticCustomError("cpf_longo", "O CPF tem 11 números. Confira o que foi digitado.")
    return cpf


CpfDigitado = Annotated[str | None, AfterValidator(_validar_cpf)]


def _exigir_contato(contatos: list) -> list:
    if not contatos:
        raise PydanticCustomError("contato_obrigatorio", CONTATO_OBRIGATORIO)
    return contatos


class PessoaBase(BaseModel):
    nome: str
    data_nascimento: date
    rg: str | None = None
    cpf: str | None = None
    profissao: str | None = None
    endereco: str | None = None
    ponto_referencia: str | None = None
    id_municipio: int | None = None
    id_estado: int | None = None
    id_hospital: int | None = None
    observacao: str | None = None


class PessoaContatoBase(BaseModel):
    numero: str
    nome_contato: str | None = None
    observacao: str | None = None
    principal: bool = False


class PessoaContatoCreate(PessoaContatoBase):
    numero: Annotated[str, AfterValidator(_validar_numero)]


class PessoaContatoUpdate(PessoaContatoCreate):
    pass


class PessoaContatoResponse(PessoaContatoBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    id_pessoa: int


class PessoaCreate(PessoaBase):
    cpf: CpfDigitado = None
    # Composição familiar aninhada: a pessoa ainda não existe pra usar o
    # sub-recurso próprio (POST /pessoas/{id}/composicao-familiar), então o
    # front manda os membros junto na criação e o service grava tudo numa
    # transação só. Mesma trava de perfil do sub-recurso é checada no
    # router (ver `exigir_perfil` em composicao_familiar) — não dá pra
    # confiar só em esconder a aba no front.
    composicao_familiar: list[ComposicaoFamiliarCreate] = []
    # Contatos aninhados: mesmo motivo acima — POST /pessoas/{id}/contatos
    # exige uma pessoa já existente, então os telefones digitados na
    # criação são mandados junto e gravados na mesma transação.
    # Obrigatório ter ao menos um (`validate_default`: a mensagem é a mesma
    # quando o campo nem vem).
    contatos: Annotated[list[PessoaContatoCreate], AfterValidator(_exigir_contato)] = Field(
        default=[], validate_default=True
    )


class PessoaUpdate(PessoaBase):
    cpf: CpfDigitado = None


class ItemAbertoResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    descricao_material: str
    numero_patrimonio: str | None


class EmprestimoAbertoResponse(BaseModel):
    """Empréstimo ativo com algum item não devolvido; `itens` traz só esses."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    data_emprestimo: date | None
    data_devolucao: date | None
    vencido: bool
    itens: list[ItemAbertoResponse]


class PessoaResumoResponse(BaseModel):
    """Shape enxuto usado na listagem/consulta — sem os campos mais pesados."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    nome: str
    cpf: str | None
    telefone_principal: str | None
    data_nascimento: date
    tem_foto: bool
    emprestimos_abertos: list[EmprestimoAbertoResponse]


class PessoaResponse(PessoaBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    ativo: bool
    data_cadastro: date | None
    tem_foto: bool
    telefone_principal: str | None
