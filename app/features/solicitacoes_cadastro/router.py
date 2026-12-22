from datetime import date

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import JSONResponse, Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.features.auth.dependencies import UsuarioLogado, usuario_atual
from app.features.pessoas import identidade
from app.features.pessoas.service import ContatoObrigatorio, FotoInvalida
from app.features.solicitacoes_cadastro import service
from app.features.solicitacoes_cadastro.models import SituacaoSolicitacaoCadastro
from app.features.solicitacoes_cadastro.schemas import (
    SolicitacaoAprovar,
    SolicitacaoCadastroResponse,
    SolicitacaoCadastroResumoResponse,
)

router = APIRouter()


@router.get("", dependencies=[Depends(usuario_atual)])
def listar(
    situacao: SituacaoSolicitacaoCadastro | None = None,
    busca: str | None = None,
    solicitacao_inicio: date | None = None,
    solicitacao_fim: date | None = None,
    skip: int = 0,
    take: int = 50,
    db: Session = Depends(get_db),
) -> dict:
    # Listar/aprovar/revogar exige login (`usuario_atual`) — só a criação
    # (abaixo) é pública, pra ser possível pelo próprio celular do paciente
    # sem sessão nenhuma.
    itens, total = service.listar(
        db,
        situacao=situacao,
        busca=busca,
        solicitacao_inicio=solicitacao_inicio,
        solicitacao_fim=solicitacao_fim,
        skip=skip,
        take=take,
    )
    return {
        "items": [SolicitacaoCadastroResumoResponse.model_validate(s) for s in itens],
        "total": total,
    }


@router.post("", response_model=SolicitacaoCadastroResponse, status_code=201)
def criar(
    nome: str = Form(...),
    data_nascimento: date = Form(...),
    cpf: str | None = Form(None),
    telefone: str | None = Form(None),
    arquivo: UploadFile | None = File(None),
    db: Session = Depends(get_db),
) -> SolicitacaoCadastroResponse:
    # Público, sem login — mesmo padrão de `POST /pessoas` (ver
    # app/features/pessoas/router.py): é assim que o paciente se
    # auto-cadastra pelo próprio celular, antes de existir qualquer sessão.
    conteudo = arquivo.file.read() if arquivo is not None else None
    content_type = arquivo.content_type if arquivo is not None else None
    try:
        solicitacao = service.criar(
            db, nome, data_nascimento, cpf, telefone, conteudo, content_type
        )
    except FotoInvalida as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except (service.TelefoneInvalido, service.CpfInvalido) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return SolicitacaoCadastroResponse.model_validate(solicitacao)


@router.get("/{solicitacao_id}/foto", dependencies=[Depends(usuario_atual)])
def obter_foto(solicitacao_id: int, db: Session = Depends(get_db)) -> Response:
    solicitacao = service.buscar(db, solicitacao_id)
    if solicitacao is None or solicitacao.foto is None:
        raise HTTPException(status_code=404, detail="Foto não encontrada")
    return Response(
        content=solicitacao.foto, media_type=solicitacao.foto_content_type or "image/jpeg"
    )


@router.post("/{solicitacao_id}/aprovar", response_model=SolicitacaoCadastroResponse)
def aprovar(
    solicitacao_id: int,
    dados: SolicitacaoAprovar | None = None,
    usuario: UsuarioLogado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> SolicitacaoCadastroResponse | JSONResponse:
    solicitacao = service.buscar(db, solicitacao_id)
    if solicitacao is None:
        raise HTTPException(status_code=404, detail="Solicitação não encontrada")
    dados = dados or SolicitacaoAprovar()
    try:
        solicitacao = service.aprovar(db, solicitacao, usuario, dados)
    except (service.SolicitacaoJaAnalisada, ContatoObrigatorio) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except identidade.ERROS as exc:
        return identidade.resposta_de_erro(exc)
    return SolicitacaoCadastroResponse.model_validate(solicitacao)


@router.post("/{solicitacao_id}/revogar", response_model=SolicitacaoCadastroResponse)
def revogar(
    solicitacao_id: int,
    usuario: UsuarioLogado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> SolicitacaoCadastroResponse:
    solicitacao = service.buscar(db, solicitacao_id)
    if solicitacao is None:
        raise HTTPException(status_code=404, detail="Solicitação não encontrada")
    try:
        solicitacao = service.revogar(db, solicitacao, usuario.id)
    except service.SolicitacaoJaAnalisada as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return SolicitacaoCadastroResponse.model_validate(solicitacao)
