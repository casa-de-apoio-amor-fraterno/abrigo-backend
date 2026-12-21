from sqlalchemy import select
from sqlalchemy.orm import Session

from app.features.hospitais.models import Hospital
from app.features.hospitais.schemas import HospitalCreate, HospitalUpdate, SituacaoHospital


def listar(
    db: Session,
    apenas_ativos: bool = True,
    situacao: SituacaoHospital | None = None,
    busca: str | None = None,
) -> list[Hospital]:
    """`situacao` é o filtro da consulta e, quando informada, vale no lugar de
    `apenas_ativos`, que os campos de seleção das outras telas usam."""
    situacao = situacao or ("ativos" if apenas_ativos else "todos")
    consulta = select(Hospital).order_by(Hospital.nome, Hospital.id)
    if situacao != "todos":
        consulta = consulta.where(Hospital.ativo.is_(situacao == "ativos"))
    if busca:
        consulta = consulta.where(Hospital.nome.icontains(busca, autoescape=True))
    return list(db.scalars(consulta).all())


def buscar(db: Session, hospital_id: int) -> Hospital | None:
    return db.get(Hospital, hospital_id)


def criar(db: Session, dados: HospitalCreate) -> Hospital:
    hospital = Hospital(**dados.model_dump())
    db.add(hospital)
    db.commit()
    db.refresh(hospital)
    return hospital


def atualizar(db: Session, hospital: Hospital, dados: HospitalUpdate) -> Hospital:
    for campo, valor in dados.model_dump().items():
        setattr(hospital, campo, valor)
    db.commit()
    db.refresh(hospital)
    return hospital


def inativar(db: Session, hospital: Hospital) -> None:
    hospital.ativo = False
    db.commit()
