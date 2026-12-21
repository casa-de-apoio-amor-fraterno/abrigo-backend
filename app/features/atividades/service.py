from datetime import UTC, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.features.atividades.schemas import AtividadeResponse
from app.features.emprestimos.models import EmprestimoHistorico
from app.features.estadias.models import EstadiaHistorico

ITEM_INCLUIDO = "Item incluído"

ESTADIA = {
    "Inclusão": "Estadia cadastrada",
    "Alteração": "Estadia alterada",
    "Encerramento": "Estadia encerrada",
}
EMPRESTIMO = {
    "Inclusão": "Empréstimo solidário cadastrado",
    "Alteração": "Empréstimo solidário alterado",
    ITEM_INCLUIDO: "Material incluído em empréstimo",
    "Item alterado": "Material de empréstimo alterado",
    "Renovação": "Empréstimo solidário renovado",
    "Contrato assinado": "Contrato de empréstimo assinado",
    "Renovação assinada": "Renovação de empréstimo assinada",
}

# Um empréstimo com vários materiais grava uma linha para cada um.
_MESMO_MOMENTO = timedelta(minutes=1)
_FOLGA = 5


def _ultimas(db: Session, modelo, tipos: dict[str, str], limite: int) -> list:
    return list(
        db.scalars(
            select(modelo)
            .options(joinedload(modelo.usuario))
            .where(modelo.tipo.in_(tipos))
            .order_by(modelo.data_cadastro.desc(), modelo.id.desc())
            .limit(limite * _FOLGA)
        )
    )


def _acao_emprestimo(registro: EmprestimoHistorico) -> str:
    # A observação de item é montada pelo próprio service de empréstimos.
    if registro.tipo == "Item alterado" and registro.observacao.endswith("(situação: Devolvido)"):
        return "Material de empréstimo devolvido"
    return EMPRESTIMO[registro.tipo]


def listar(db: Session, limite: int) -> list[AtividadeResponse]:
    linhas = [
        (r, ESTADIA[r.tipo], f"/estadias/{r.id_estadia}/editar")
        for r in _ultimas(db, EstadiaHistorico, ESTADIA, limite)
    ] + [
        (r, _acao_emprestimo(r), f"/emprestimos/{r.id_emprestimo}/editar")
        for r in _ultimas(db, EmprestimoHistorico, EMPRESTIMO, limite)
    ]
    # Do mais antigo para o mais novo: assim o cadastro vem antes dos materiais dele.
    linhas.sort(key=lambda linha: (linha[0].data_cadastro, linha[0].id))

    atividades: list[AtividadeResponse] = []
    vistas: dict[tuple, object] = {}
    for registro, acao, caminho in linhas:
        quando = registro.data_cadastro
        chaves = [(caminho, registro.id_usuario, acao)]
        if registro.tipo == ITEM_INCLUIDO:
            chaves.append((caminho, registro.id_usuario, EMPRESTIMO["Inclusão"]))
        repetida = any(c in vistas and quando - vistas[c] <= _MESMO_MOMENTO for c in chaves)
        if repetida:
            continue
        vistas[chaves[0]] = quando
        atividades.append(
            AtividadeResponse(
                quando=quando.replace(tzinfo=UTC),
                acao=acao,
                autor=registro.nome_usuario,
                caminho=caminho,
            )
        )
    return atividades[::-1][:limite]
