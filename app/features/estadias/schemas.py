from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.features.estadias.models import SituacaoEstadia, TipoPessoaEstadia, UnidadeTempoEstadia


class EstadiaBase(BaseModel):
    id_pessoa: int
    id_quarto: int
    id_usuario: int
    id_hospital: int | None = None
    data_entrada: datetime
    data_saida: datetime | None = None
    tempo_estadia: str | None = Field(
        default=None,
        deprecated="Legado, somente leitura. Use tempo_estadia_valor + tempo_estadia_unidade.",
    )
    tempo_estadia_valor: int | None = None
    tempo_estadia_unidade: UnidadeTempoEstadia | None = None
    tipo_pessoa: TipoPessoaEstadia = TipoPessoaEstadia.PACIENTE
    situacao: SituacaoEstadia
    observacao: str | None = None


class EstadiaAcompanhanteBase(BaseModel):
    id_pessoa: int
    data_entrada: datetime
    data_saida: datetime | None = None
    grau_parentesco: str | None = None
    # Opcional — o acompanhante também ocupa um dos leitos do quarto do
    # paciente (diferente de `Estadia.tipo_pessoa == ACOMPANHANTE`, que é
    # uma estadia própria; ver `models.py`).
    ocupa_leito: bool = False


class EstadiaAcompanhanteCreate(EstadiaAcompanhanteBase):
    pass


class EstadiaAcompanhanteResponse(EstadiaAcompanhanteBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    id_estadia: int


class EstadiaCreate(EstadiaBase):
    # Acompanhantes aninhados: a estadia ainda não existe pra usar o
    # sub-recurso próprio (POST /estadias/{id}/acompanhantes), então o
    # front manda os acompanhantes junto na criação e o service grava tudo
    # numa transação só (mesmo padrão de `PessoaCreate.composicao_familiar`).
    acompanhantes: list[EstadiaAcompanhanteCreate] = []


class EstadiaUpdate(EstadiaBase):
    pass


class EstadiaAcompanhanteEncerrarRequest(BaseModel):
    data_saida: datetime | None = None


class EstadiaEncerrarRequest(BaseModel):
    data_saida: datetime | None = None
    # Calculado no frontend a partir de data_entrada/data_saida (ver
    # estadia.legacy.md) — opcional aqui pra não quebrar quem chama esse
    # endpoint sem informar (fica None, mesmo comportamento de sempre).
    tempo_estadia_valor: int | None = None
    tempo_estadia_unidade: UnidadeTempoEstadia | None = None
    # Opcional só pra não quebrar chamadas existentes que ainda não mandam
    # esse campo — sem ele, o encerramento não fica registrado no
    # histórico (ver `EstadiaHistorico`/`service.encerrar`), mas o resto do
    # fluxo funciona normalmente. O autor gravado é sempre o usuário do login.
    id_usuario: int | None = None


class EstadiaResumoResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    id_pessoa: int
    id_quarto: int
    data_entrada: datetime
    data_saida: datetime | None
    situacao: SituacaoEstadia
    tipo_pessoa: TipoPessoaEstadia
    tempo_estadia_valor: int | None
    tempo_estadia_unidade: UnidadeTempoEstadia | None


class EstadiaResponse(EstadiaBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    nome_usuario: str
    ativo: bool | None


class EstadiaHistoricoResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    id_estadia: int
    id_usuario: int
    nome_usuario: str
    tipo: str
    observacao: str
    data_cadastro: datetime
