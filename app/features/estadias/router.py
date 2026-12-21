from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.features.auth.dependencies import UsuarioLogado, usuario_atual
from app.features.estadias import service
from app.features.estadias.models import SituacaoEstadia, TipoPessoaEstadia
from app.features.estadias.schemas import (
    EstadiaAcompanhanteCreate,
    EstadiaAcompanhanteEncerrarRequest,
    EstadiaAcompanhanteResponse,
    EstadiaCreate,
    EstadiaEncerrarRequest,
    EstadiaHistoricoResponse,
    EstadiaResponse,
    EstadiaResumoResponse,
    EstadiaUpdate,
)

router = APIRouter(dependencies=[Depends(usuario_atual)])


@router.get("")
def listar(
    id_pessoa: int | None = None,
    id_pessoa_acompanhante: int | None = None,
    situacao: SituacaoEstadia | None = None,
    busca: str | None = None,
    data_entrada_inicio: date | None = None,
    data_entrada_fim: date | None = None,
    data_saida_inicio: date | None = None,
    data_saida_fim: date | None = None,
    skip: int = 0,
    take: int = 50,
    db: Session = Depends(get_db),
) -> dict:
    itens, total = service.listar(
        db,
        id_pessoa=id_pessoa,
        id_pessoa_acompanhante=id_pessoa_acompanhante,
        situacao=situacao,
        busca=busca,
        data_entrada_inicio=data_entrada_inicio,
        data_entrada_fim=data_entrada_fim,
        data_saida_inicio=data_saida_inicio,
        data_saida_fim=data_saida_fim,
        skip=skip,
        take=take,
    )
    return {"items": [EstadiaResumoResponse.model_validate(e) for e in itens], "total": total}


@router.get("/{estadia_id}", response_model=EstadiaResponse)
def buscar(estadia_id: int, db: Session = Depends(get_db)) -> EstadiaResponse:
    estadia = service.buscar(db, estadia_id)
    if estadia is None:
        raise HTTPException(status_code=404, detail="Estadia não encontrada")
    return EstadiaResponse.model_validate(estadia)


@router.post("", response_model=EstadiaResponse, status_code=201)
def criar(
    dados: EstadiaCreate,
    usuario: UsuarioLogado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> EstadiaResponse:
    if dados.acompanhantes and dados.tipo_pessoa != TipoPessoaEstadia.PACIENTE:
        raise HTTPException(
            status_code=400, detail="Só estadias de paciente podem ter acompanhantes"
        )
    return EstadiaResponse.model_validate(service.criar(db, dados, usuario.id))


@router.put("/{estadia_id}", response_model=EstadiaResponse)
def atualizar(
    estadia_id: int,
    dados: EstadiaUpdate,
    usuario: UsuarioLogado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> EstadiaResponse:
    estadia = service.buscar(db, estadia_id)
    if estadia is None:
        raise HTTPException(status_code=404, detail="Estadia não encontrada")
    if dados.tipo_pessoa != TipoPessoaEstadia.PACIENTE and service.listar_acompanhantes(db, estadia_id):
        raise HTTPException(
            status_code=400,
            detail="Não é possível mudar o tipo de pessoa: esta estadia já tem acompanhantes",
        )
    return EstadiaResponse.model_validate(service.atualizar(db, estadia, dados, usuario.id))


@router.post("/{estadia_id}/encerrar", response_model=EstadiaResponse)
def encerrar(
    estadia_id: int,
    dados: EstadiaEncerrarRequest = EstadiaEncerrarRequest(),
    usuario: UsuarioLogado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> EstadiaResponse:
    estadia = service.buscar(db, estadia_id)
    if estadia is None:
        raise HTTPException(status_code=404, detail="Estadia não encontrada")
    estadia = service.encerrar(
        db,
        estadia,
        dados.data_saida,
        dados.tempo_estadia_valor,
        dados.tempo_estadia_unidade,
        usuario.id if dados.id_usuario is not None else None,
    )
    return EstadiaResponse.model_validate(estadia)


@router.get("/{estadia_id}/acompanhantes", response_model=list[EstadiaAcompanhanteResponse])
def listar_acompanhantes(estadia_id: int, db: Session = Depends(get_db)) -> list[EstadiaAcompanhanteResponse]:
    estadia = service.buscar(db, estadia_id)
    if estadia is None:
        raise HTTPException(status_code=404, detail="Estadia não encontrada")
    return [
        EstadiaAcompanhanteResponse.model_validate(a)
        for a in service.listar_acompanhantes(db, estadia_id)
    ]


@router.post(
    "/{estadia_id}/acompanhantes", response_model=EstadiaAcompanhanteResponse, status_code=201
)
def adicionar_acompanhante(
    estadia_id: int, dados: EstadiaAcompanhanteCreate, db: Session = Depends(get_db)
) -> EstadiaAcompanhanteResponse:
    estadia = service.buscar(db, estadia_id)
    if estadia is None:
        raise HTTPException(status_code=404, detail="Estadia não encontrada")
    if estadia.tipo_pessoa != TipoPessoaEstadia.PACIENTE:
        raise HTTPException(
            status_code=400, detail="Só estadias de paciente podem ter acompanhantes"
        )
    return EstadiaAcompanhanteResponse.model_validate(
        service.adicionar_acompanhante(db, estadia_id, dados)
    )


@router.post(
    "/{estadia_id}/acompanhantes/{acompanhante_id}/encerrar", response_model=EstadiaAcompanhanteResponse
)
def encerrar_acompanhante(
    estadia_id: int,
    acompanhante_id: int,
    dados: EstadiaAcompanhanteEncerrarRequest = EstadiaAcompanhanteEncerrarRequest(),
    db: Session = Depends(get_db),
) -> EstadiaAcompanhanteResponse:
    acompanhante = service.buscar_acompanhante(db, estadia_id, acompanhante_id)
    if acompanhante is None:
        raise HTTPException(status_code=404, detail="Acompanhante não encontrado")
    return EstadiaAcompanhanteResponse.model_validate(
        service.encerrar_acompanhante(db, acompanhante, dados.data_saida)
    )


@router.get("/{estadia_id}/historico", response_model=list[EstadiaHistoricoResponse])
def listar_historico(estadia_id: int, db: Session = Depends(get_db)) -> list[EstadiaHistoricoResponse]:
    estadia = service.buscar(db, estadia_id)
    if estadia is None:
        raise HTTPException(status_code=404, detail="Estadia não encontrada")
    return [
        EstadiaHistoricoResponse.model_validate(h) for h in service.listar_historico(db, estadia_id)
    ]
