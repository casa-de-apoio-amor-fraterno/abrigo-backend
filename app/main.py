import logging
import os
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse

from app.core.config import settings
from app.core.datas import DataForaDoLimite
from app.features.atividades.router import router as atividades_router
from app.features.auth.router import router as auth_router
from app.features.avaliacao_social.router import router as avaliacao_social_router
from app.features.composicao_familiar.router import router as composicao_familiar_router
from app.features.contrato_demo.router import router as contrato_demo_router
from app.features.emprestimos.router import router as emprestimos_router
from app.features.emprestimos.router_publico import router as assinatura_publica_router
from app.features.estadias.router import router as estadias_router
from app.features.estados.router import router as estados_router
from app.features.hospitais.router import router as hospitais_router
from app.features.materiais.router import router as materiais_router
from app.features.materiais_locais.router import router as materiais_locais_router
from app.features.municipios.router import router as municipios_router
from app.features.parametros.router import router as parametros_router
from app.features.pessoas.router import router as pessoas_router
from app.features.quartos.router import router as quartos_router
from app.features.relatorios.router import router as relatorios_router
from app.features.solicitacoes_cadastro.router import router as solicitacoes_cadastro_router
from app.features.voluntarios.router import router as voluntarios_router

logger = logging.getLogger("app")

app = FastAPI(title="Abrigo — Casa de Apoio Amor Fraterno", version="0.1.0")


@app.exception_handler(Exception)
async def excecao_nao_tratada(request: Request, exc: Exception) -> JSONResponse:
    # Sem isto, uma exceção não prevista vazava detalhe interno (stack
    # trace/mensagem da lib) na resposta em vez de um erro genérico —
    # exceções esperadas (HTTPException, validação do Pydantic) continuam
    # tratadas pelos handlers próprios do FastAPI, mais específicos que este.
    logger.exception("Erro não tratado em %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Erro interno do servidor"})


@app.exception_handler(DataForaDoLimite)
async def data_fora_do_limite(_: Request, exc: DataForaDoLimite) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": str(exc)})


app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router, prefix="/api/auth", tags=["auth"])
app.include_router(
    contrato_demo_router, prefix="/api/contrato-demo", tags=["contrato-demo (protótipo)"]
)
app.include_router(atividades_router, prefix="/api/atividades", tags=["atividades"])
app.include_router(pessoas_router, prefix="/api/pessoas", tags=["pessoas"])
app.include_router(estados_router, prefix="/api/estados", tags=["estados"])
app.include_router(municipios_router, prefix="/api/municipios", tags=["municipios"])
app.include_router(hospitais_router, prefix="/api/hospitais", tags=["hospitais"])
app.include_router(quartos_router, prefix="/api/quartos", tags=["quartos"])
app.include_router(estadias_router, prefix="/api/estadias", tags=["estadias"])
app.include_router(voluntarios_router, prefix="/api/voluntarios", tags=["voluntarios"])
app.include_router(materiais_router, prefix="/api/materiais", tags=["materiais"])
app.include_router(materiais_locais_router, prefix="/api/materiais-locais", tags=["materiais-locais"])
app.include_router(emprestimos_router, prefix="/api/emprestimos", tags=["emprestimos"])
app.include_router(
    assinatura_publica_router, prefix="/api/assinatura", tags=["assinatura-publica (sem login)"]
)
app.include_router(parametros_router, prefix="/api/parametros", tags=["parametros"])
app.include_router(relatorios_router, prefix="/api/relatorios", tags=["relatorios"])
app.include_router(
    solicitacoes_cadastro_router,
    prefix="/api/solicitacoes-cadastro",
    tags=["solicitacoes-cadastro"],
)
app.include_router(
    avaliacao_social_router,
    prefix="/api/pessoas/{pessoa_id}/avaliacoes-sociais",
    tags=["avaliacao-social"],
)
app.include_router(
    composicao_familiar_router,
    prefix="/api/pessoas/{pessoa_id}/composicao-familiar",
    tags=["composicao-familiar"],
)


@app.get("/api/config")
def configuracao() -> dict[str, str]:
    """Pública: diz ao frontend onde fica o login."""
    return {"url_caaf": settings.url_caaf}


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


# Serve o build de produção do Angular (`npm run build` em abrigo-frontend)
# pelo mesmo processo/porta da API — pensado pra dar pro cliente uma build
# de teste com uma única porta pra abrir no firewall (ver
# docs/build-de-teste.md), não é a topologia definitiva de produção. Só
# ativa se a pasta existir (não interfere no fluxo normal de dev com `ng
# serve`, nem nos testes, que não geram esse build). Caminho e diretório
# irmão de abrigo-backend por padrão; `FRONTEND_DIST_DIR` sobrescreve.
_DIST_PADRAO = Path(__file__).resolve().parent.parent.parent / "abrigo-frontend/dist/abrigo-frontend/browser"
_frontend_dist = Path(os.environ.get("FRONTEND_DIST_DIR", _DIST_PADRAO)).resolve()

if _frontend_dist.is_dir():

    @app.get("/{caminho_completo:path}")
    async def servir_frontend(caminho_completo: str) -> FileResponse:
        candidato = (_frontend_dist / caminho_completo).resolve()
        # Serve o arquivo estático (JS/CSS/imagem) se existir; qualquer
        # outra rota (as do Angular Router, ex. /pessoas/5/editar) cai no
        # index.html — é o próprio Angular, no navegador, que resolve a
        # rota certa a partir da URL. `is_relative_to` impede path
        # traversal (ex. `caminho_completo="../../.env"`).
        if candidato.is_file() and candidato.is_relative_to(_frontend_dist):
            return FileResponse(candidato)
        return FileResponse(_frontend_dist / "index.html")
