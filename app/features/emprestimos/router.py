from datetime import date

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.features.auth.dependencies import UsuarioLogado, usuario_atual
from app.features.emprestimos import envio_contrato, link_assinatura, service
from app.features.emprestimos.schemas import (
    AlertaVencimentoEmprestimo,
    EmprestimoContratoCreate,
    EmprestimoContratoResponse,
    EmprestimoCreate,
    EmprestimoDevolverRequest,
    EmprestimoHistoricoResponse,
    EmprestimoItemCreate,
    EmprestimoItemResponse,
    EmprestimoItemUpdate,
    EmprestimoRenovarRequest,
    EmprestimoResponse,
    EmprestimoResumoResponse,
    EmprestimoUpdate,
    LinkAssinaturaAtivoResponse,
    LinkAssinaturaResponse,
    ReenviarContratoRequest,
    SituacaoEmprestimo,
    SituacaoEnvioEmailResponse,
    VencimentoEmprestimo,
)
from app.shared.imagem import Base64Invalido

router = APIRouter(dependencies=[Depends(usuario_atual)])


@router.get("")
def listar(
    id_pessoa: int | None = None,
    situacao: SituacaoEmprestimo | None = None,
    busca: str | None = None,
    responsavel: str | None = None,
    vencimento: VencimentoEmprestimo | None = None,
    data_emprestimo_inicio: date | None = None,
    data_emprestimo_fim: date | None = None,
    data_devolucao_inicio: date | None = None,
    data_devolucao_fim: date | None = None,
    skip: int = 0,
    take: int = 50,
    db: Session = Depends(get_db),
) -> dict:
    itens, total = service.listar(
        db,
        id_pessoa=id_pessoa,
        situacao=situacao,
        busca=busca,
        responsavel=responsavel,
        vencimento=vencimento,
        data_emprestimo_inicio=data_emprestimo_inicio,
        data_emprestimo_fim=data_emprestimo_fim,
        data_devolucao_inicio=data_devolucao_inicio,
        data_devolucao_fim=data_devolucao_fim,
        skip=skip,
        take=take,
    )
    service.anexar_resumo(db, itens)
    return {"items": [EmprestimoResumoResponse.model_validate(e) for e in itens], "total": total}


@router.get("/alertas-vencimento", response_model=list[AlertaVencimentoEmprestimo])
def listar_alertas_vencimento(
    dias: int = service.DIAS_HORIZONTE_ALERTA_VENCIMENTO, db: Session = Depends(get_db)
) -> list[AlertaVencimentoEmprestimo]:
    return [
        AlertaVencimentoEmprestimo.model_validate(alerta)
        for alerta in service.listar_alertas_vencimento(db, dias_horizonte=dias)
    ]


@router.get("/envio-email", response_model=SituacaoEnvioEmailResponse)
def situacao_envio_email(db: Session = Depends(get_db)) -> dict[str, bool]:
    """Para a tela avisar que o envio está desligado, sem revelar endereços."""
    return envio_contrato.situacao_geral(db)


@router.get("/{emprestimo_id}", response_model=EmprestimoResponse)
def buscar(emprestimo_id: int, db: Session = Depends(get_db)) -> EmprestimoResponse:
    emprestimo = service.buscar(db, emprestimo_id)
    if emprestimo is None:
        raise HTTPException(status_code=404, detail="Empréstimo não encontrado")
    return EmprestimoResponse.model_validate(emprestimo)


@router.post("", response_model=EmprestimoResponse, status_code=201)
def criar(
    dados: EmprestimoCreate,
    usuario: UsuarioLogado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> EmprestimoResponse:
    try:
        return EmprestimoResponse.model_validate(service.criar(db, dados, usuario.id))
    except service.MaterialJaNoEmprestimo as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.put("/{emprestimo_id}", response_model=EmprestimoResponse)
def atualizar(
    emprestimo_id: int,
    dados: EmprestimoUpdate,
    usuario: UsuarioLogado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> EmprestimoResponse:
    emprestimo = service.buscar(db, emprestimo_id)
    if emprestimo is None:
        raise HTTPException(status_code=404, detail="Empréstimo não encontrado")
    try:
        atualizado = service.atualizar(db, emprestimo, dados, usuario.id)
    except service.ResponsavelJaAssinou as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return EmprestimoResponse.model_validate(atualizado)


@router.delete("/{emprestimo_id}", status_code=204)
def inativar(emprestimo_id: int, db: Session = Depends(get_db)) -> None:
    emprestimo = service.buscar(db, emprestimo_id)
    if emprestimo is None:
        raise HTTPException(status_code=404, detail="Empréstimo não encontrado")
    service.inativar(db, emprestimo)


@router.post("/{emprestimo_id}/devolver", response_model=EmprestimoResponse)
def devolver(
    emprestimo_id: int,
    dados: EmprestimoDevolverRequest,
    usuario: UsuarioLogado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> EmprestimoResponse:
    emprestimo = service.buscar(db, emprestimo_id)
    if emprestimo is None:
        raise HTTPException(status_code=404, detail="Empréstimo não encontrado")
    return EmprestimoResponse.model_validate(
        service.devolver(db, emprestimo, usuario.id, dados.data_devolucao)
    )


@router.post("/{emprestimo_id}/renovar", response_model=EmprestimoResponse)
def renovar(
    emprestimo_id: int,
    dados: EmprestimoRenovarRequest,
    usuario: UsuarioLogado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> EmprestimoResponse:
    emprestimo = service.buscar(db, emprestimo_id)
    if emprestimo is None:
        raise HTTPException(status_code=404, detail="Empréstimo não encontrado")
    try:
        renovado = service.renovar(db, emprestimo, usuario.id, dados.dias, dados.ids_itens_devolver)
    except service.RenovacaoInvalida as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return EmprestimoResponse.model_validate(renovado)


@router.get("/{emprestimo_id}/itens", response_model=list[EmprestimoItemResponse])
def listar_itens(emprestimo_id: int, db: Session = Depends(get_db)) -> list[EmprestimoItemResponse]:
    emprestimo = service.buscar(db, emprestimo_id)
    if emprestimo is None:
        raise HTTPException(status_code=404, detail="Empréstimo não encontrado")
    return [EmprestimoItemResponse.model_validate(i) for i in service.listar_itens(db, emprestimo_id)]


@router.post("/{emprestimo_id}/itens", response_model=EmprestimoItemResponse, status_code=201)
def adicionar_item(
    emprestimo_id: int,
    dados: EmprestimoItemCreate,
    usuario: UsuarioLogado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> EmprestimoItemResponse:
    emprestimo = service.buscar(db, emprestimo_id)
    if emprestimo is None:
        raise HTTPException(status_code=404, detail="Empréstimo não encontrado")
    try:
        item = service.adicionar_item(db, emprestimo_id, dados, usuario.id)
        return EmprestimoItemResponse.model_validate(item)
    except service.MaterialJaNoEmprestimo as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.put("/{emprestimo_id}/itens/{item_id}", response_model=EmprestimoItemResponse)
def atualizar_item(
    emprestimo_id: int,
    item_id: int,
    dados: EmprestimoItemUpdate,
    usuario: UsuarioLogado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> EmprestimoItemResponse:
    item = service.buscar_item(db, item_id)
    if item is None or item.id_emprestimo != emprestimo_id:
        raise HTTPException(status_code=404, detail="Item de empréstimo não encontrado")
    try:
        return EmprestimoItemResponse.model_validate(service.atualizar_item(db, item, dados, usuario.id))
    except service.MaterialJaNoEmprestimo as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/{emprestimo_id}/historico", response_model=list[EmprestimoHistoricoResponse])
def listar_historico(emprestimo_id: int, db: Session = Depends(get_db)) -> list[EmprestimoHistoricoResponse]:
    emprestimo = service.buscar(db, emprestimo_id)
    if emprestimo is None:
        raise HTTPException(status_code=404, detail="Empréstimo não encontrado")
    return [
        EmprestimoHistoricoResponse.model_validate(h) for h in service.listar_historico(db, emprestimo_id)
    ]


@router.get("/{emprestimo_id}/contratos", response_model=list[EmprestimoContratoResponse])
def listar_contratos(emprestimo_id: int, db: Session = Depends(get_db)) -> list[EmprestimoContratoResponse]:
    emprestimo = service.buscar(db, emprestimo_id)
    if emprestimo is None:
        raise HTTPException(status_code=404, detail="Empréstimo não encontrado")
    return [EmprestimoContratoResponse.model_validate(c) for c in service.listar_contratos(db, emprestimo_id)]


@router.get("/{emprestimo_id}/contratos/{contrato_id}/pdf")
def obter_pdf_contrato(emprestimo_id: int, contrato_id: int, db: Session = Depends(get_db)) -> Response:
    contrato = service.buscar_contrato(db, contrato_id)
    if contrato is None or contrato.id_emprestimo != emprestimo_id:
        raise HTTPException(status_code=404, detail="Contrato não encontrado")
    return Response(content=contrato.pdf, media_type="application/pdf")


@router.post(
    "/{emprestimo_id}/contrato",
    response_model=EmprestimoContratoResponse,
    status_code=201,
)
def assinar_contrato(
    emprestimo_id: int,
    dados: EmprestimoContratoCreate,
    tarefas: BackgroundTasks,
    usuario: UsuarioLogado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> EmprestimoContratoResponse:
    emprestimo = service.buscar(db, emprestimo_id)
    if emprestimo is None:
        raise HTTPException(status_code=404, detail="Empréstimo não encontrado")
    try:
        contrato = service.criar_contrato(
            db,
            emprestimo,
            usuario.id,
            dados.assinatura_png_base64,
            dados.tipo,
            dados.email if "email" in dados.model_fields_set else service.MANTER,
        )
    except service.ContratoJaAssinado as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except service.RenovacaoSemContratoOriginal as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except service.ContratoDadosIncompletos as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Base64Invalido as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    envio_contrato.agendar(tarefas, db, contrato)
    return EmprestimoContratoResponse.model_validate(contrato)


@router.post(
    "/{emprestimo_id}/contratos/{contrato_id}/reenviar", response_model=EmprestimoContratoResponse
)
def reenviar_contrato(
    emprestimo_id: int,
    contrato_id: int,
    dados: ReenviarContratoRequest,
    usuario: UsuarioLogado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> EmprestimoContratoResponse:
    # Responde 200 mesmo se o envio falhar: a situação vem no contrato.
    contrato = service.buscar_contrato(db, contrato_id)
    if contrato is None or contrato.id_emprestimo != emprestimo_id:
        raise HTTPException(status_code=404, detail="Contrato não encontrado")
    try:
        contrato = envio_contrato.reenviar(db, contrato, dados.destino, usuario.id)
    except envio_contrato.EnvioIndisponivel as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return EmprestimoContratoResponse.model_validate(contrato)


@router.post("/{emprestimo_id}/links-assinatura", response_model=LinkAssinaturaResponse, status_code=201)
def criar_link_assinatura(
    emprestimo_id: int,
    usuario: UsuarioLogado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> LinkAssinaturaResponse:
    # Só pra contrato pendente (sem "Comodato" assinado) — ver
    # `link_assinatura.criar_link`. O token só é devolvido aqui.
    emprestimo = service.buscar(db, emprestimo_id)
    if emprestimo is None:
        raise HTTPException(status_code=404, detail="Empréstimo não encontrado")
    try:
        link, token, codigo = link_assinatura.criar_link(db, emprestimo, usuario.id)
    except service.ContratoJaAssinado as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except link_assinatura.PessoaSemCpf as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return LinkAssinaturaResponse(id=link.id, token=token, codigo=codigo, expira_em=link.expira_em)


@router.get("/{emprestimo_id}/links-assinatura", response_model=list[LinkAssinaturaAtivoResponse])
def listar_links_assinatura(emprestimo_id: int, db: Session = Depends(get_db)) -> list[LinkAssinaturaAtivoResponse]:
    if service.buscar(db, emprestimo_id) is None:
        raise HTTPException(status_code=404, detail="Empréstimo não encontrado")
    return [
        LinkAssinaturaAtivoResponse.model_validate(link) for link in link_assinatura.listar_ativos(db, emprestimo_id)
    ]


@router.delete("/{emprestimo_id}/links-assinatura/{link_id}", status_code=204)
def revogar_link_assinatura(emprestimo_id: int, link_id: int, db: Session = Depends(get_db)) -> None:
    if not link_assinatura.revogar(db, emprestimo_id, link_id):
        raise HTTPException(status_code=404, detail="Link não encontrado")
