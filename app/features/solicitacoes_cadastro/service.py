import re
from datetime import UTC, date, datetime, time, timedelta, timezone

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.features.auth.dependencies import UsuarioLogado
from app.features.pessoas import identidade
from app.features.pessoas.models import TAMANHO_NUMERO_CONTATO, Pessoa, PessoaContato
from app.features.pessoas.service import (
    TAMANHO_MAXIMO_FOTO_BYTES,
    TIPOS_FOTO_PERMITIDOS,
    ContatoObrigatorio,
    FotoInvalida,
    digitos_da_busca,
    somente_digitos,
)
from app.features.solicitacoes_cadastro.models import (
    SituacaoSolicitacaoCadastro,
    SolicitacaoCadastroPaciente,
)
from app.features.solicitacoes_cadastro.schemas import SolicitacaoAprovar
from app.shared.cpf import cpf_valido, sem_pontuacao

# Horário de Brasília, fixo desde o fim do horário de verão (2019).
FUSO_LOCAL = timezone(timedelta(hours=-3))


class SolicitacaoJaAnalisada(Exception):
    pass


class CpfInvalido(Exception):
    pass


class TelefoneInvalido(Exception):
    pass


def _inicio_do_dia_utc(dia: date) -> datetime:
    """Meia-noite local em UTC sem fuso, como `data_solicitacao` é gravada."""
    return datetime.combine(dia, time.min, FUSO_LOCAL).astimezone(UTC).replace(tzinfo=None)


def listar(
    db: Session,
    situacao: SituacaoSolicitacaoCadastro | None = None,
    busca: str | None = None,
    solicitacao_inicio: date | None = None,
    solicitacao_fim: date | None = None,
    skip: int = 0,
    take: int = 50,
) -> tuple[list[SolicitacaoCadastroPaciente], int]:
    consulta = select(SolicitacaoCadastroPaciente)
    if situacao is not None:
        consulta = consulta.where(SolicitacaoCadastroPaciente.situacao == situacao)
    if busca:
        termo = f"%{busca}%"
        condicoes = [
            SolicitacaoCadastroPaciente.nome.ilike(termo),
            SolicitacaoCadastroPaciente.cpf.ilike(termo),
        ]
        if digitos := digitos_da_busca(busca):
            condicoes += [
                somente_digitos(coluna).like(f"%{digitos}%")
                for coluna in (
                    SolicitacaoCadastroPaciente.cpf,
                    SolicitacaoCadastroPaciente.telefone,
                )
            ]
        consulta = consulta.where(or_(*condicoes))
    if solicitacao_inicio is not None:
        consulta = consulta.where(
            SolicitacaoCadastroPaciente.data_solicitacao >= _inicio_do_dia_utc(solicitacao_inicio)
        )
    if solicitacao_fim is not None:
        consulta = consulta.where(
            SolicitacaoCadastroPaciente.data_solicitacao
            < _inicio_do_dia_utc(solicitacao_fim) + timedelta(days=1)
        )

    total = db.scalar(select(func.count()).select_from(consulta.subquery())) or 0
    itens = db.scalars(
        consulta.order_by(SolicitacaoCadastroPaciente.data_solicitacao.desc())
        .offset(skip)
        .limit(take)
    ).all()
    return list(itens), total


def buscar(db: Session, solicitacao_id: int) -> SolicitacaoCadastroPaciente | None:
    return db.get(SolicitacaoCadastroPaciente, solicitacao_id)


def criar(
    db: Session,
    nome: str,
    data_nascimento: date,
    cpf: str | None,
    telefone: str | None,
    foto_conteudo: bytes | None,
    foto_content_type: str | None,
) -> SolicitacaoCadastroPaciente:
    # O telefone vira o primeiro contato da pessoa na aprovação.
    telefone = (telefone or "").strip()
    if not telefone:
        raise TelefoneInvalido("Informe um telefone para contato.")
    if len(telefone) > TAMANHO_NUMERO_CONTATO:
        raise TelefoneInvalido(f"O telefone pode ter até {TAMANHO_NUMERO_CONTATO} caracteres.")
    cpf = sem_pontuacao(cpf)
    if cpf and not re.fullmatch(r"[0-9]{11}", cpf):
        raise CpfInvalido("O CPF tem 11 números. Confira o que foi digitado.")
    if cpf and not cpf_valido(cpf):
        raise CpfInvalido("CPF inválido. Confira os números.")
    if foto_conteudo is not None:
        if foto_content_type not in TIPOS_FOTO_PERMITIDOS:
            raise FotoInvalida("Formato de imagem não suportado — envie JPEG, PNG ou WebP.")
        if len(foto_conteudo) > TAMANHO_MAXIMO_FOTO_BYTES:
            raise FotoInvalida("Imagem maior que o limite permitido (5MB).")

    solicitacao = SolicitacaoCadastroPaciente(
        nome=nome,
        data_nascimento=data_nascimento,
        cpf=cpf,
        telefone=telefone,
        foto=foto_conteudo,
        foto_content_type=foto_content_type,
        situacao=SituacaoSolicitacaoCadastro.PENDENTE,
        # Coluna `DateTime` sem timezone (mesmo padrão de
        # `Estadia.data_entrada`/`EmprestimoHistorico.data_cadastro`).
        data_solicitacao=datetime.now(UTC).replace(tzinfo=None),
    )
    db.add(solicitacao)
    db.commit()
    db.refresh(solicitacao)
    return solicitacao


def aprovar(
    db: Session,
    solicitacao: SolicitacaoCadastroPaciente,
    usuario: UsuarioLogado,
    dados: SolicitacaoAprovar,
) -> SolicitacaoCadastroPaciente:
    # Aprovar duas vezes ao mesmo tempo criaria a pessoa em dobro.
    db.refresh(solicitacao, with_for_update=True)
    if solicitacao.situacao != SituacaoSolicitacaoCadastro.PENDENTE:
        raise SolicitacaoJaAnalisada("Esta solicitação já foi analisada.")

    # Solicitações antigas podem não ter telefone: aí quem aprova informa.
    telefone = (solicitacao.telefone or "").strip()
    if telefone:
        primeiro_contato = PessoaContato(numero=telefone, principal=True)
    elif dados.contato is not None:
        primeiro_contato = PessoaContato(**{**dados.contato.model_dump(), "principal": True})
    else:
        raise ContatoObrigatorio("Esta solicitação não tem telefone. Informe um contato.")

    pessoa = Pessoa(
        nome=solicitacao.nome.strip(),
        data_nascimento=solicitacao.data_nascimento,
        cpf=solicitacao.cpf,
        data_cadastro=date.today(),
        foto=solicitacao.foto,
        foto_content_type=solicitacao.foto_content_type,
        contatos=[primeiro_contato],
    )
    db.add(pessoa)
    db.flush()  # gera pessoa.id sem fechar a transação, pra usar como FK abaixo

    solicitacao.situacao = SituacaoSolicitacaoCadastro.APROVADA
    solicitacao.id_pessoa = pessoa.id
    solicitacao.id_usuario_analise = usuario.id
    solicitacao.data_analise = datetime.now(UTC).replace(tzinfo=None)
    db.flush()
    identidade.ligar(
        db,
        pessoa,
        # Solicitação antiga pode ter CPF inválido, e não há como corrigi-la.
        cpf_aceito=None if cpf_valido(solicitacao.cpf or "") else solicitacao.cpf,
        nome_conferido=dados.confirmar_nome_diferente,
        token=usuario.token,
    )
    db.commit()
    db.refresh(solicitacao)
    return solicitacao


def revogar(
    db: Session, solicitacao: SolicitacaoCadastroPaciente, id_usuario: int
) -> SolicitacaoCadastroPaciente:
    if solicitacao.situacao != SituacaoSolicitacaoCadastro.PENDENTE:
        raise SolicitacaoJaAnalisada("Esta solicitação já foi analisada.")

    solicitacao.situacao = SituacaoSolicitacaoCadastro.REVOGADA
    solicitacao.id_usuario_analise = id_usuario
    solicitacao.data_analise = datetime.now(UTC).replace(tzinfo=None)
    db.commit()
    db.refresh(solicitacao)
    return solicitacao
