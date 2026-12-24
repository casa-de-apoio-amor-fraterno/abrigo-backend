import re
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import ColumnElement, exists, func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.datas import conferir_nascimento
from app.features.composicao_familiar.models import ComposicaoFamiliar
from app.features.emprestimos.models import Emprestimo, EmprestimoItem
from app.features.materiais.models import Material
from app.features.pessoas import identidade
from app.features.pessoas.models import Pessoa, PessoaContato
from app.features.pessoas.schemas import (
    PessoaContatoCreate,
    PessoaContatoUpdate,
    PessoaCreate,
    PessoaUpdate,
)


class ContatoObrigatorio(Exception):
    pass


@dataclass
class ItemAberto:
    descricao_material: str
    numero_patrimonio: str | None


@dataclass
class EmprestimoAberto:
    id: int
    data_emprestimo: date | None
    data_devolucao: date | None
    vencido: bool
    itens: list[ItemAberto] = field(default_factory=list)


def somente_digitos(coluna) -> ColumnElement[str]:
    """A coluna sem a pontuação usual de CPF e telefone."""
    for caractere in ".-()/ ":
        coluna = func.replace(coluna, caractere, "")
    return coluna


def digitos_da_busca(busca: str) -> str | None:
    """Os dígitos do termo, se ele for só um número ("123.456", "(42) 9999").
    Em "Maria 2" devolve `None`: ali o 2 não é pedaço de CPF."""
    if not re.fullmatch(r"[\d\s().\-/]+", busca):
        return None
    return re.sub(r"\D", "", busca) or None


def _nao_devolvido() -> ColumnElement[bool]:
    # `is_distinct_from`, e não `!=`: item legado sem situação (NULL) também
    # está em aberto, como em `emprestimos.service._recalcular_situacao`.
    return EmprestimoItem.situacao.is_distinct_from("Devolvido")


def listar(
    db: Session,
    busca: str | None = None,
    cadastro_inicio: date | None = None,
    cadastro_fim: date | None = None,
    com_emprestimo_aberto: bool = False,
    sem_contato: bool = False,
    conferir_cpf: bool = False,
    skip: int = 0,
    take: int = 50,
) -> tuple[list[Pessoa], int]:
    consulta = select(Pessoa).where(Pessoa.ativo.is_(True)).options(selectinload(Pessoa.contatos))
    if busca:
        termo = f"%{busca}%"
        condicoes = [Pessoa.nome.ilike(termo), Pessoa.cpf.ilike(termo)]
        if digitos := digitos_da_busca(busca):
            condicoes.append(somente_digitos(Pessoa.cpf).like(f"%{digitos}%"))
            condicoes.append(
                Pessoa.contatos.any(somente_digitos(PessoaContato.numero).like(f"%{digitos}%"))
            )
        consulta = consulta.where(or_(*condicoes))
    # Cadastros antigos sem data ficam de fora quando há período.
    if cadastro_inicio is not None:
        consulta = consulta.where(Pessoa.data_cadastro >= cadastro_inicio)
    if cadastro_fim is not None:
        consulta = consulta.where(Pessoa.data_cadastro <= cadastro_fim)
    if com_emprestimo_aberto:
        consulta = consulta.where(
            exists().where(
                Emprestimo.id_pessoa == Pessoa.id,
                Emprestimo.ativo.is_(True),
                EmprestimoItem.id_emprestimo == Emprestimo.id,
                _nao_devolvido(),
            )
        )
    if sem_contato:
        consulta = consulta.where(~Pessoa.contatos.any())
    ordem = [Pessoa.nome, Pessoa.id]
    problemas = identidade.problemas_de_cpf(db) if conferir_cpf else {}
    if conferir_cpf:
        consulta = consulta.where(Pessoa.id.in_(problemas))
        # Pelo CPF: as fichas em dobro ficam uma embaixo da outra.
        ordem.insert(0, somente_digitos(Pessoa.cpf))

    total = db.scalar(select(func.count()).select_from(consulta.subquery())) or 0
    itens = list(db.scalars(consulta.order_by(*ordem).offset(skip).limit(take)))
    for pessoa in itens:
        pessoa.problema_cpf = problemas.get(pessoa.id)  # type: ignore[attr-defined]
    return itens, total


def anexar_emprestimos_abertos(db: Session, pessoas: list[Pessoa]) -> list[Pessoa]:
    """Anexa `emprestimos_abertos` (atributo transiente) a cada pessoa da
    listagem, com uma consulta só para a página inteira."""
    por_pessoa: dict[int, dict[int, EmprestimoAberto]] = {pessoa.id: {} for pessoa in pessoas}
    if pessoas:
        hoje = date.today()
        consulta = (
            select(
                Emprestimo.id,
                Emprestimo.id_pessoa,
                Emprestimo.data_emprestimo,
                Emprestimo.data_devolucao,
                Material.descricao,
                Material.numero_patrimonio,
            )
            .join(EmprestimoItem, EmprestimoItem.id_emprestimo == Emprestimo.id)
            .join(Material, Material.id == EmprestimoItem.id_material)
            .where(
                Emprestimo.id_pessoa.in_(por_pessoa),
                Emprestimo.ativo.is_(True),
                _nao_devolvido(),
            )
            # Prazo mais próximo primeiro; sem prazo, no fim.
            .order_by(
                Emprestimo.data_devolucao.is_(None),
                Emprestimo.data_devolucao,
                Emprestimo.id,
                EmprestimoItem.id,
            )
        )
        for linha in db.execute(consulta):
            emprestimo = por_pessoa[linha.id_pessoa].setdefault(
                linha.id,
                EmprestimoAberto(
                    id=linha.id,
                    data_emprestimo=linha.data_emprestimo,
                    data_devolucao=linha.data_devolucao,
                    vencido=linha.data_devolucao is not None and linha.data_devolucao < hoje,
                ),
            )
            emprestimo.itens.append(ItemAberto(linha.descricao, linha.numero_patrimonio))
    for pessoa in pessoas:
        pessoa.emprestimos_abertos = list(por_pessoa[pessoa.id].values())  # type: ignore[attr-defined]
    return pessoas


def buscar(db: Session, pessoa_id: int) -> Pessoa | None:
    return db.get(Pessoa, pessoa_id)


def criar(db: Session, dados: PessoaCreate, token: str) -> Pessoa:
    conferir_nascimento(dados.data_nascimento)
    campos_pessoa = dados.model_dump(
        exclude={"composicao_familiar", "contatos", "confirmar_nome_diferente"}
    )
    pessoa = Pessoa(**campos_pessoa, data_cadastro=date.today())
    db.add(pessoa)
    db.flush()  # gera pessoa.id sem fechar a transação, pra usar como FK abaixo

    for membro in dados.composicao_familiar:
        db.add(ComposicaoFamiliar(id_pessoa=pessoa.id, **membro.model_dump()))

    for contato in dados.contatos:
        db.add(PessoaContato(id_pessoa=pessoa.id, **contato.model_dump()))

    db.flush()
    identidade.ligar(db, pessoa, nome_conferido=dados.confirmar_nome_diferente, token=token)
    db.commit()
    db.refresh(pessoa)
    return pessoa


def atualizar(db: Session, pessoa: Pessoa, dados: PessoaUpdate, token: str) -> Pessoa:
    # Trava a ficha: duas correções ao mesmo tempo deixariam o CAAF com uma e o
    # Abrigo com a outra.
    db.refresh(pessoa, with_for_update=True)
    # Há pessoas antigas sem contato: abrem e aparecem na lista, mas só podem
    # ser salvas depois de ganhar um (POST /pessoas/{id}/contatos).
    if not pessoa.contatos:
        raise ContatoObrigatorio("Informe ao menos um contato antes de salvar.")
    conferir_nascimento(dados.data_nascimento, pessoa.data_nascimento)
    # O hospital não está mais nesta tela (fica na estadia). O que já foi gravado
    # não pode ser apagado por ela.
    antes = (pessoa.nome, pessoa.cpf)
    for campo, valor in dados.model_dump(
        exclude={"id_hospital", "confirmar_nome_diferente"}
    ).items():
        setattr(pessoa, campo, valor)
    db.flush()
    if pessoa.caaf_id is None or (pessoa.nome, pessoa.cpf) != antes:
        identidade.ligar(
            db,
            pessoa,
            cpf_aceito=antes[1],
            nome_conferido=dados.confirmar_nome_diferente,
            token=token,
        )
    db.commit()
    db.refresh(pessoa)
    return pessoa


def inativar(db: Session, pessoa: Pessoa) -> None:
    pessoa.ativo = False
    db.commit()


TIPOS_FOTO_PERMITIDOS = {"image/jpeg", "image/png", "image/webp"}
TAMANHO_MAXIMO_FOTO_BYTES = 5 * 1024 * 1024


class FotoInvalida(Exception):
    pass


def salvar_foto(db: Session, pessoa: Pessoa, conteudo: bytes, content_type: str | None) -> Pessoa:
    if content_type not in TIPOS_FOTO_PERMITIDOS:
        raise FotoInvalida("Formato de imagem não suportado — envie JPEG, PNG ou WebP.")
    if len(conteudo) > TAMANHO_MAXIMO_FOTO_BYTES:
        raise FotoInvalida("Imagem maior que o limite permitido (5MB).")

    pessoa.foto = conteudo
    pessoa.foto_content_type = content_type
    db.commit()
    db.refresh(pessoa)
    return pessoa


def remover_foto(db: Session, pessoa: Pessoa) -> None:
    pessoa.foto = None
    pessoa.foto_content_type = None
    db.commit()


def listar_contatos(db: Session, pessoa_id: int) -> list[PessoaContato]:
    consulta = select(PessoaContato).where(PessoaContato.id_pessoa == pessoa_id)
    return list(db.scalars(consulta.order_by(PessoaContato.id)).all())


def buscar_contato(db: Session, contato_id: int) -> PessoaContato | None:
    return db.get(PessoaContato, contato_id)


def criar_contato(db: Session, pessoa_id: int, dados: PessoaContatoCreate) -> PessoaContato:
    contato = PessoaContato(id_pessoa=pessoa_id, **dados.model_dump())
    db.add(contato)
    db.commit()
    db.refresh(contato)
    return contato


def atualizar_contato(
    db: Session, contato: PessoaContato, dados: PessoaContatoUpdate
) -> PessoaContato:
    for campo, valor in dados.model_dump().items():
        setattr(contato, campo, valor)
    db.commit()
    db.refresh(contato)
    return contato


def remover_contato(db: Session, contato: PessoaContato) -> None:
    # Trava a pessoa: sem isso, duas remoções ao mesmo tempo veriam o contato
    # uma da outra e a pessoa ficaria sem nenhum.
    db.execute(select(Pessoa.id).where(Pessoa.id == contato.id_pessoa).with_for_update())
    outros = db.scalar(
        select(func.count())
        .select_from(PessoaContato)
        .where(PessoaContato.id_pessoa == contato.id_pessoa, PessoaContato.id != contato.id)
    )
    if not outros:
        raise ContatoObrigatorio(
            "Este é o único contato da pessoa. Inclua outro antes de remover este."
        )
    db.delete(contato)
    db.commit()
