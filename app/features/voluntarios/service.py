from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.datas import conferir_nascimento
from app.features.voluntarios.models import Voluntario, VoluntarioContato
from app.features.voluntarios.schemas import (
    SituacaoVoluntario,
    VoluntarioContatoCreate,
    VoluntarioContatoUpdate,
    VoluntarioCreate,
    VoluntarioUpdate,
)


def listar(
    db: Session,
    busca: str | None = None,
    situacao: SituacaoVoluntario = "ativos",
    skip: int = 0,
    take: int = 50,
) -> tuple[list[Voluntario], int]:
    consulta = select(Voluntario).options(selectinload(Voluntario.contatos))
    if situacao != "todos":
        consulta = consulta.where(Voluntario.ativo.is_(situacao == "ativos"))
    if busca:
        termo = f"%{busca}%"
        consulta = consulta.where(
            or_(
                Voluntario.nome.ilike(termo),
                Voluntario.cpf.ilike(termo),
                Voluntario.setor.ilike(termo),
            )
        )

    total = db.scalar(select(func.count()).select_from(consulta.subquery())) or 0
    itens = db.scalars(
        consulta.order_by(Voluntario.nome, Voluntario.id).offset(skip).limit(take)
    ).all()
    return list(itens), total


def buscar(db: Session, voluntario_id: int) -> Voluntario | None:
    return db.get(Voluntario, voluntario_id)


def criar(db: Session, dados: VoluntarioCreate) -> Voluntario:
    conferir_nascimento(dados.data_nascimento)
    campos_voluntario = dados.model_dump(exclude={"contatos"})
    voluntario = Voluntario(**campos_voluntario)
    db.add(voluntario)
    db.flush()  # gera voluntario.id sem fechar a transação, pra usar como FK abaixo

    for contato in dados.contatos:
        db.add(VoluntarioContato(id_voluntario=voluntario.id, **contato.model_dump()))

    db.commit()
    db.refresh(voluntario)
    return voluntario


def atualizar(db: Session, voluntario: Voluntario, dados: VoluntarioUpdate) -> Voluntario:
    conferir_nascimento(dados.data_nascimento, voluntario.data_nascimento)
    for campo, valor in dados.model_dump().items():
        setattr(voluntario, campo, valor)
    db.commit()
    db.refresh(voluntario)
    return voluntario


def inativar(db: Session, voluntario: Voluntario) -> None:
    voluntario.ativo = False
    db.commit()


def listar_contatos(db: Session, voluntario_id: int) -> list[VoluntarioContato]:
    consulta = select(VoluntarioContato).where(VoluntarioContato.id_voluntario == voluntario_id)
    return list(db.scalars(consulta.order_by(VoluntarioContato.id)).all())


def buscar_contato(db: Session, contato_id: int) -> VoluntarioContato | None:
    return db.get(VoluntarioContato, contato_id)


def criar_contato(db: Session, voluntario_id: int, dados: VoluntarioContatoCreate) -> VoluntarioContato:
    contato = VoluntarioContato(id_voluntario=voluntario_id, **dados.model_dump())
    db.add(contato)
    db.commit()
    db.refresh(contato)
    return contato


def atualizar_contato(
    db: Session, contato: VoluntarioContato, dados: VoluntarioContatoUpdate
) -> VoluntarioContato:
    for campo, valor in dados.model_dump().items():
        setattr(contato, campo, valor)
    db.commit()
    db.refresh(contato)
    return contato


def remover_contato(db: Session, contato: VoluntarioContato) -> None:
    db.delete(contato)
    db.commit()
