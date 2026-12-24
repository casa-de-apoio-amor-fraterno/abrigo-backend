from datetime import date

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import JSONResponse, Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.features.auth.dependencies import ASSISTENTE_SOCIAL, UsuarioLogado, usuario_atual
from app.features.pessoas import identidade, service
from app.features.pessoas.schemas import (
    PessoaContatoCreate,
    PessoaContatoResponse,
    PessoaContatoUpdate,
    PessoaCreate,
    PessoaResponse,
    PessoaResumoResponse,
    PessoaUpdate,
)

router = APIRouter()


@router.get("", dependencies=[Depends(usuario_atual)])
def listar(
    busca: str | None = None,
    cadastro_inicio: date | None = None,
    cadastro_fim: date | None = None,
    com_emprestimo_aberto: bool = False,
    sem_contato: bool = False,
    conferir_cpf: bool = False,
    skip: int = 0,
    take: int = 50,
    db: Session = Depends(get_db),
) -> dict:
    itens, total = service.listar(
        db,
        busca=busca,
        cadastro_inicio=cadastro_inicio,
        cadastro_fim=cadastro_fim,
        com_emprestimo_aberto=com_emprestimo_aberto,
        sem_contato=sem_contato,
        conferir_cpf=conferir_cpf,
        skip=skip,
        take=take,
    )
    service.anexar_emprestimos_abertos(db, itens)
    return {"items": [PessoaResumoResponse.model_validate(p) for p in itens], "total": total}


@router.get("/{pessoa_id}", response_model=PessoaResponse)
def buscar(
    pessoa_id: int,
    usuario: UsuarioLogado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> PessoaResponse:
    pessoa = service.buscar(db, pessoa_id)
    if pessoa is None:
        raise HTTPException(status_code=404, detail="Pessoa não encontrada")
    return PessoaResponse.model_validate(identidade.atualizar_copia(db, pessoa, usuario.token))


@router.post(
    "", response_model=PessoaResponse, status_code=201, dependencies=[Depends(usuario_atual)]
)
def criar(
    dados: PessoaCreate,
    usuario: UsuarioLogado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> PessoaResponse | JSONResponse:
    # Exige login: o auto-cadastro público de verdade é
    # `POST /api/solicitacoes-cadastro`, que passa por aprovação de um
    # usuário logado antes de virar `Pessoa` (ver
    # app/features/solicitacoes_cadastro/router.py). Esta rota criava
    # `Pessoa` diretamente sem exigir login, o que contornava por completo
    # aquele fluxo de aprovação.
    if dados.composicao_familiar and usuario.perfil != ASSISTENTE_SOCIAL:
        raise HTTPException(status_code=403, detail="Acesso restrito a este perfil")
    try:
        return PessoaResponse.model_validate(service.criar(db, dados, usuario.token))
    except identidade.ERROS as exc:
        return identidade.resposta_de_erro(exc)


@router.put("/{pessoa_id}", response_model=PessoaResponse)
def atualizar(
    pessoa_id: int,
    dados: PessoaUpdate,
    usuario: UsuarioLogado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> PessoaResponse | JSONResponse:
    pessoa = service.buscar(db, pessoa_id)
    if pessoa is None:
        raise HTTPException(status_code=404, detail="Pessoa não encontrada")
    try:
        return PessoaResponse.model_validate(service.atualizar(db, pessoa, dados, usuario.token))
    except service.ContatoObrigatorio as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except identidade.ERROS as exc:
        return identidade.resposta_de_erro(exc)


@router.delete("/{pessoa_id}", status_code=204, dependencies=[Depends(usuario_atual)])
def inativar(pessoa_id: int, db: Session = Depends(get_db)) -> None:
    pessoa = service.buscar(db, pessoa_id)
    if pessoa is None:
        raise HTTPException(status_code=404, detail="Pessoa não encontrada")
    service.inativar(db, pessoa)


@router.get("/{pessoa_id}/foto", dependencies=[Depends(usuario_atual)])
def obter_foto(pessoa_id: int, db: Session = Depends(get_db)) -> Response:
    pessoa = service.buscar(db, pessoa_id)
    if pessoa is None or pessoa.foto is None:
        raise HTTPException(status_code=404, detail="Foto não encontrada")
    return Response(content=pessoa.foto, media_type=pessoa.foto_content_type or "image/jpeg")


@router.put(
    "/{pessoa_id}/foto", response_model=PessoaResponse, dependencies=[Depends(usuario_atual)]
)
def salvar_foto(
    pessoa_id: int, arquivo: UploadFile = File(...), db: Session = Depends(get_db)
) -> PessoaResponse:
    pessoa = service.buscar(db, pessoa_id)
    if pessoa is None:
        raise HTTPException(status_code=404, detail="Pessoa não encontrada")

    conteudo = arquivo.file.read()
    try:
        pessoa = service.salvar_foto(db, pessoa, conteudo, arquivo.content_type)
    except service.FotoInvalida as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return PessoaResponse.model_validate(pessoa)


@router.delete("/{pessoa_id}/foto", status_code=204, dependencies=[Depends(usuario_atual)])
def remover_foto(pessoa_id: int, db: Session = Depends(get_db)) -> None:
    pessoa = service.buscar(db, pessoa_id)
    if pessoa is None:
        raise HTTPException(status_code=404, detail="Pessoa não encontrada")
    service.remover_foto(db, pessoa)


@router.get(
    "/{pessoa_id}/contatos",
    response_model=list[PessoaContatoResponse],
    dependencies=[Depends(usuario_atual)],
)
def listar_contatos(pessoa_id: int, db: Session = Depends(get_db)) -> list[PessoaContatoResponse]:
    return [PessoaContatoResponse.model_validate(c) for c in service.listar_contatos(db, pessoa_id)]


@router.post(
    "/{pessoa_id}/contatos",
    response_model=PessoaContatoResponse,
    status_code=201,
    dependencies=[Depends(usuario_atual)],
)
def criar_contato(
    pessoa_id: int, dados: PessoaContatoCreate, db: Session = Depends(get_db)
) -> PessoaContatoResponse:
    pessoa = service.buscar(db, pessoa_id)
    if pessoa is None:
        raise HTTPException(status_code=404, detail="Pessoa não encontrada")
    return PessoaContatoResponse.model_validate(service.criar_contato(db, pessoa_id, dados))


@router.put(
    "/{pessoa_id}/contatos/{contato_id}",
    response_model=PessoaContatoResponse,
    dependencies=[Depends(usuario_atual)],
)
def atualizar_contato(
    pessoa_id: int, contato_id: int, dados: PessoaContatoUpdate, db: Session = Depends(get_db)
) -> PessoaContatoResponse:
    contato = service.buscar_contato(db, contato_id)
    if contato is None or contato.id_pessoa != pessoa_id:
        raise HTTPException(status_code=404, detail="Contato não encontrado")
    return PessoaContatoResponse.model_validate(service.atualizar_contato(db, contato, dados))


@router.delete(
    "/{pessoa_id}/contatos/{contato_id}", status_code=204, dependencies=[Depends(usuario_atual)]
)
def remover_contato(pessoa_id: int, contato_id: int, db: Session = Depends(get_db)) -> None:
    contato = service.buscar_contato(db, contato_id)
    if contato is None or contato.id_pessoa != pessoa_id:
        raise HTTPException(status_code=404, detail="Contato não encontrado")
    try:
        service.remover_contato(db, contato)
    except service.ContatoObrigatorio as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
