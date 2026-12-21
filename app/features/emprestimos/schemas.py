from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic_core import PydanticCustomError

from app.shared.cpf import cpf_valido, so_digitos
from app.shared.email import EmailOpcional

# Situação de empréstimo/item: combo fechado no legado (constantes de
# `CasaApoio.Material.Constants.pas`, reaproveitadas por Emprestimo apesar
# do nome da unit) — só 3 estados reais, tanto no item (`rgpSituacao`,
# `dscItemEmprestimo`) quanto no cabeçalho.
#
# `Emprestimo.situacao` (cabeçalho) **não é digitada pelo usuário** — no
# legado o campo é `TcxDBTextEdit` com `Enabled = False`, e é recalculada
# automaticamente por `AtualizarSituacaoEmprestimo`
# (untFrmManutencaoEmprestimo.pas) toda vez que um item é salvo, com
# prioridade Renovado > Pendente > Devolvido (qualquer item Renovado vence;
# senão qualquer item Pendente vence; só vira Devolvido se todos os itens
# estiverem Devolvido; sem itens, default Pendente). Ver
# `_recalcular_situacao` em service.py.
SituacaoEmprestimo = Literal["Pendente", "Renovado", "Devolvido"]


# Filtro por prazo na consulta; só conta o que ainda não foi devolvido.
VencimentoEmprestimo = Literal["proximo", "vencido"]


class ResponsavelResponse(BaseModel):
    nome: str
    cpf: str
    telefone: str | None = None
    endereco: str | None = None
    parentesco: str | None = None


class Responsavel(BaseModel):
    """Quem retira e assina no lugar de quem usa o material. O CPF é
    obrigatório: vai no contrato e confirma a identidade na assinatura por link."""

    nome: str = Field(min_length=3, max_length=100)
    cpf: str
    telefone: str | None = Field(default=None, max_length=60)
    endereco: str | None = Field(default=None, max_length=150)
    parentesco: str | None = Field(default=None, max_length=40)

    @field_validator("nome", "telefone", "endereco", "parentesco", mode="before")
    @classmethod
    def _limpar(cls, valor: object) -> object:
        return (" ".join(valor.split()) or None) if isinstance(valor, str) else valor

    @field_validator("cpf")
    @classmethod
    def _conferir_cpf(cls, valor: str) -> str:
        cpf = so_digitos(valor)
        if not cpf_valido(cpf):
            raise PydanticCustomError("cpf", "O CPF do responsável é inválido.")
        return cpf


class EmprestimoBase(BaseModel):
    # Quem usa o material. Quem assina pode ser outra pessoa: ver `responsavel`.
    id_pessoa: int
    id_usuario: int
    numero_contrato: str | None = None
    observacao: str | None = None
    # Prazo do aluguel — nível empréstimo, não item (ver models.Emprestimo):
    # um único prazo vale pra todos os itens do mesmo empréstimo.
    # `data_devolucao` é prevista, digitada aqui; a efetiva é calculada pelo
    # backend (ver `EmprestimoResponse.data_devolucao_efetiva`).
    data_emprestimo: date | None = None
    data_devolucao: date | None = None


class EmprestimoEntrada(EmprestimoBase):
    # Vazio: quem usa é quem assina. Na alteração, campo que não veio não muda.
    responsavel: Responsavel | None = None
    email_assinante: EmailOpcional = None


class EmprestimoItemBase(BaseModel):
    id_material: int
    situacao: SituacaoEmprestimo | None = None
    renovacao: str | None = None


class EmprestimoItemCreate(EmprestimoItemBase):
    # Aceito por compatibilidade: o histórico usa o usuário do login.
    id_usuario: int


class EmprestimoItemUpdate(EmprestimoItemCreate):
    pass


class EmprestimoItemResponse(EmprestimoItemBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    id_emprestimo: int
    # Anexados pelo service a partir de `Material` (não são colunas de
    # `emprestimo_item`) — usados pelo front pra mostrar descrição,
    # miniatura e número do patrimônio do material na listagem de itens,
    # sem round-trip extra.
    descricao_material: str
    tem_foto_material: bool
    numero_patrimonio_material: str | None


class EmprestimoCreate(EmprestimoEntrada):
    # Itens aninhados: o empréstimo ainda não existe pra usar o sub-recurso
    # próprio (POST /emprestimos/{id}/itens), então o front manda os itens
    # junto na criação e o service grava tudo numa transação só (mesmo
    # padrão de `PessoaCreate.composicao_familiar`).
    itens: list[EmprestimoItemCreate] = []


class EmprestimoUpdate(EmprestimoEntrada):
    pass


class EmprestimoDevolverRequest(BaseModel):
    # Aceito por compatibilidade: o histórico usa o usuário do login.
    id_usuario: int
    data_devolucao: date | None = None


class EmprestimoRenovarRequest(BaseModel):
    # Aceito por compatibilidade: o histórico usa o usuário do login.
    id_usuario: int
    # Quantos dias somar à data prevista de devolução atual (ou a partir de
    # hoje, se o empréstimo ainda não tinha prazo) — ver `service.renovar`.
    dias: int = Field(gt=0)
    # Itens do empréstimo que voltaram agora, em vez de serem renovados
    # (pedido do time, 2026-09-30: histórico antigo mostra renovações em que
    # parte dos itens foi devolvida e parte renovada). Todo item não
    # devolvido que *não* estiver aqui é renovado — ver `service.renovar`.
    ids_itens_devolver: list[int] = Field(default_factory=list)


class EmprestimoItemResumoResponse(BaseModel):
    # Versão enxuta do item pra listagem de empréstimos — anexada pelo
    # service (`anexar_itens_resumo`), sem round-trip extra por empréstimo.
    model_config = ConfigDict(from_attributes=True)

    situacao: str | None
    descricao_material: str
    numero_patrimonio_material: str | None


class EmprestimoResumoResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    id_pessoa: int
    situacao: SituacaoEmprestimo
    numero_contrato: str | None
    data_emprestimo: date | None
    data_devolucao: date | None
    # Anexado pelo service, junto com os itens.
    nome_pessoa: str
    responsavel_nome: str | None
    itens: list[EmprestimoItemResumoResponse] = Field(default_factory=list)


class EmprestimoResponse(EmprestimoBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    situacao: SituacaoEmprestimo
    ativo: bool
    responsavel: ResponsavelResponse | None
    email_assinante: str | None
    # Gravada automaticamente pelo backend quando `situacao` (calculada a
    # partir dos itens) vira "Devolvido" — não é aceita como input do
    # cliente, ao contrário de `data_devolucao` (prevista, na base).
    data_devolucao_efetiva: date | None


class EmprestimoHistoricoResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    id_emprestimo: int
    id_usuario: int
    nome_usuario: str
    tipo: str
    observacao: str
    data_cadastro: datetime


# "Comodato" é o termo original (assinado uma vez, na criação do
# empréstimo); "Renovação" é um termo aditivo, assinado sempre que o prazo
# é prorrogado — pode haver vários por empréstimo. Ver
# `models.EmprestimoContrato` e `service.criar_contrato`.
TipoContrato = Literal["Comodato", "Renovação"]


class EmprestimoContratoCreate(BaseModel):
    # PNG do canvas de assinatura, em base64 — aceita tanto a string crua
    # quanto uma data URL completa (`HTMLCanvasElement.toDataURL()`). Ver
    # `app/shared/imagem.decodificar_base64_imagem`.
    assinatura_png_base64: str = Field(min_length=1)
    tipo: TipoContrato = "Comodato"
    # Se não vier, vale o e-mail que já está no empréstimo.
    email: EmailOpcional = None


class EmprestimoContratoResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    id_emprestimo: int
    id_usuario: int
    tipo: TipoContrato
    data_assinatura: datetime
    envio_assinante: str | None
    envio_diretoria: str | None


class SituacaoEnvioEmailResponse(BaseModel):
    configurado: bool
    tem_diretoria: bool


class ReenviarContratoRequest(BaseModel):
    destino: Literal["assinante", "diretoria"]


class AlertaVencimentoEmprestimo(BaseModel):
    """Um item de empréstimo ainda não devolvido, com a devolução prevista
    perto (ou já passada) — usado no painel da tela Início pra a equipe
    entrar em contato com a pessoa e/ou finalizar o empréstimo. Ver
    `service.listar_alertas_vencimento`."""

    id_emprestimo: int
    id_item: int
    id_pessoa: int
    nome_pessoa: str
    telefone_pessoa: str | None
    # Quem assinou, quando não é quem usa.
    responsavel_nome: str | None
    responsavel_telefone: str | None
    descricao_material: str
    numero_patrimonio_material: str | None
    data_devolucao: date
    # Negativo quando já venceu (dias em atraso), positivo quando ainda
    # falta — o front decide a cor a partir daqui (ver home.page.ts).
    dias_restantes: int


class LinkAssinaturaResponse(BaseModel):
    """Resposta da criação: o `token` só existe aqui (é guardado apenas o
    hash) — quem gerou monta o link com ele e o entrega à pessoa."""

    id: int
    token: str
    # Código curto (ex.: K7M2-9PQX) — alternativa ao link, digitado em /paciente.
    codigo: str
    expira_em: datetime


class LinkAssinaturaAtivoResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    criado_em: datetime
    expira_em: datetime
    tentativas_cpf: int


class AssinaturaPublicaCpf(BaseModel):
    # Só os 4 últimos dígitos do CPF (2026-10-01, pedido do time): junto com o
    # token/código do link já basta pra confirmar, e é bem mais fácil de
    # digitar no celular.
    cpf_final: str = Field(pattern=r"^\d{4}$")


class AssinaturaPublicaPrevia(AssinaturaPublicaCpf):
    # Se não vier, vale o e-mail que já está no empréstimo.
    email: EmailOpcional = None


class AssinaturaPublicaAssinar(AssinaturaPublicaPrevia):
    assinatura_png_base64: str = Field(min_length=1)


class AssinaturaPublicaItem(BaseModel):
    descricao: str
    numero_patrimonio: str | None


class AssinaturaPublicaResumo(BaseModel):
    # Quem assina. `nome_beneficiario` só vem quando o material é para outra pessoa.
    nome_pessoa: str
    nome_beneficiario: str | None
    email: str | None
    envio_email: bool
    numero_contrato: str | None
    itens: list[AssinaturaPublicaItem]
    data_inicio: date
    data_termino: date
    dias: int
