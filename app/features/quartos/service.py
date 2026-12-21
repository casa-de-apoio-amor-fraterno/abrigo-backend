from sqlalchemy import String, cast, or_, select
from sqlalchemy.orm import Session

from app.features.estadias.models import (
    Estadia,
    EstadiaAcompanhante,
    SituacaoEstadia,
    TipoPessoaEstadia,
)
from app.features.pessoas.models import Pessoa
from app.features.quartos.models import Quarto
from app.features.quartos.schemas import QuartoCreate, QuartoUpdate, SituacaoQuarto


def _ids_por_ocupacao(db: Session, com_vaga: bool) -> list[int]:
    # Espaço sem leito (ex.: "Sala de Convivência") não tem vaga nem lota.
    return [
        q["id"]
        for q in listar_ocupacao(db)
        if q["leito"] > 0 and (len(q["ocupantes"]) < q["leito"]) == com_vaga
    ]


def listar(
    db: Session,
    apenas_ativos: bool = True,
    situacao: SituacaoQuarto | None = None,
    busca: str | None = None,
) -> list[Quarto]:
    """`situacao` é o filtro da consulta e, quando informada, vale no lugar de
    `apenas_ativos`, que os campos de seleção das outras telas usam."""
    situacao = situacao or ("ativos" if apenas_ativos else "todos")
    consulta = select(Quarto).order_by(Quarto.numero, Quarto.id)
    if situacao in ("com_vaga", "lotados"):
        consulta = consulta.where(Quarto.id.in_(_ids_por_ocupacao(db, situacao == "com_vaga")))
    elif situacao != "todos":
        consulta = consulta.where(Quarto.ativo.is_(situacao == "ativos"))
    if busca:
        consulta = consulta.where(
            or_(
                Quarto.numero.icontains(busca, autoescape=True),
                Quarto.descricao.icontains(busca, autoescape=True),
                cast(Quarto.leito, String).contains(busca, autoescape=True),
            )
        )
    return list(db.scalars(consulta).all())


def listar_ocupacao(db: Session) -> list[dict]:
    # "Situação != Finalizada" sozinho não é confiável (achado 2026-09-12,
    # ver QuartoOcupacaoResponse) — estadias 'Em acompanhamento' nunca
    # fechadas no legado inflam a contagem (ex.: quarto de 4 leitos com 39
    # estadias "ativas", algumas de 2018). Só as `leito` mais recentes por
    # quarto contam como ocupantes de verdade; o resto vira
    # `pendentes_revisao`, pra equipe finalizar manualmente.
    quartos = listar(db, apenas_ativos=True)

    linhas = db.execute(
        select(
            Estadia.id,
            Estadia.id_quarto,
            Estadia.id_pessoa,
            Estadia.data_entrada,
            Pessoa.nome,
            Estadia.tipo_pessoa,
        )
        .join(Pessoa, Pessoa.id == Estadia.id_pessoa)
        .where(Estadia.situacao == SituacaoEstadia.EM_ACOMPANHAMENTO)
        .order_by(Estadia.id_quarto, Estadia.data_entrada.desc())
    ).all()

    por_quarto: dict[int, list[dict]] = {}
    for id_estadia, id_quarto, id_pessoa, data_entrada, nome_pessoa, tipo_pessoa in linhas:
        por_quarto.setdefault(id_quarto, []).append(
            {
                "id_estadia": id_estadia,
                "id_pessoa": id_pessoa,
                "nome_pessoa": nome_pessoa,
                "data_entrada": data_entrada,
                # Titular da estadia com leito próprio já cadastrado como
                # Acompanhante (tipo_pessoa) — colorido igual ao
                # EstadiaAcompanhante.ocupa_leito abaixo, embora sejam
                # conceitos diferentes (ver Estadia.tipo_pessoa vs
                # EstadiaAcompanhante, em models.py).
                "acompanhante": tipo_pessoa == TipoPessoaEstadia.ACOMPANHANTE,
                "id_estadia_acompanhante": None,
            }
        )

    # Acompanhantes que também ocupam um leito do mesmo quarto do paciente
    # (`EstadiaAcompanhante.ocupa_leito`) — ainda presentes (`data_saida`
    # nulo) e cuja estadia do paciente segue "Em acompanhamento". Entram no
    # mesmo pool de ocupantes do quarto, disputando os `leito` lugares
    # junto com o(s) titular(es) — mesma heurística de excedente vira
    # `pendentes_revisao`.
    linhas_acompanhante = db.execute(
        select(
            Estadia.id,
            Estadia.id_quarto,
            EstadiaAcompanhante.id,
            EstadiaAcompanhante.id_pessoa,
            EstadiaAcompanhante.data_entrada,
            Pessoa.nome,
        )
        .join(Estadia, Estadia.id == EstadiaAcompanhante.id_estadia)
        .join(Pessoa, Pessoa.id == EstadiaAcompanhante.id_pessoa)
        .where(
            EstadiaAcompanhante.ocupa_leito.is_(True),
            EstadiaAcompanhante.data_saida.is_(None),
            Estadia.situacao == SituacaoEstadia.EM_ACOMPANHAMENTO,
        )
    ).all()
    for id_estadia, id_quarto, id_acompanhante, id_pessoa, data_entrada, nome_pessoa in linhas_acompanhante:
        por_quarto.setdefault(id_quarto, []).append(
            {
                "id_estadia": id_estadia,
                "id_pessoa": id_pessoa,
                "nome_pessoa": nome_pessoa,
                "data_entrada": data_entrada,
                "acompanhante": True,
                "id_estadia_acompanhante": id_acompanhante,
            }
        )

    resultado = []
    for quarto in quartos:
        todas = sorted(por_quarto.get(quarto.id, []), key=lambda linha: linha["data_entrada"], reverse=True)
        resultado.append(
            {
                "id": quarto.id,
                "numero": quarto.numero,
                "descricao": quarto.descricao,
                "leito": quarto.leito,
                "ocupantes": todas[: quarto.leito],
                "pendentes_revisao": todas[quarto.leito :],
            }
        )
    return resultado


def buscar(db: Session, quarto_id: int) -> Quarto | None:
    return db.get(Quarto, quarto_id)


def criar(db: Session, dados: QuartoCreate) -> Quarto:
    quarto = Quarto(**dados.model_dump())
    db.add(quarto)
    db.commit()
    db.refresh(quarto)
    return quarto


def atualizar(db: Session, quarto: Quarto, dados: QuartoUpdate) -> Quarto:
    for campo, valor in dados.model_dump().items():
        setattr(quarto, campo, valor)
    db.commit()
    db.refresh(quarto)
    return quarto


def inativar(db: Session, quarto: Quarto) -> None:
    quarto.ativo = False
    db.commit()
