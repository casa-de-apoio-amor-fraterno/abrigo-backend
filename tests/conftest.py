import os

# Antes de importar a aplicação: os testes nunca usam o .env nem o CAAF reais.
os.environ.update(
    DATABASE_URL="sqlite://",
    URL_CAAF="https://caaf.teste",
    CAAF_JWKS_URL="http://127.0.0.1:9/jwks",
    SMTP_SERVIDOR="",
)

from datetime import date
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core import datas, rate_limit
from app.core.database import Base, get_db
from app.features.auth import token as token_caaf
from app.features.materiais_locais.models import MaterialLocal
from app.features.pessoas import pessoa_caaf
from app.features.usuarios.models import Usuario
from app.main import app
from tests.caaf import CHAVE, PessoasDoCaaf


@pytest.fixture(autouse=True)
def chave_caaf(monkeypatch) -> None:
    monkeypatch.setattr(
        token_caaf._chaves,
        "get_signing_key_from_jwt",
        lambda _: SimpleNamespace(key=CHAVE.public_key()),
    )


@pytest.fixture()
def hoje_fixo(monkeypatch) -> date:
    """Para a trava de datas aceitar as datas fixas dos testes, em qualquer ano."""
    dia = date(2026, 12, 24)
    monkeypatch.setattr(datas, "hoje", lambda: dia)
    return dia


@pytest.fixture()
def db_session():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestSessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def client(db_session):
    def _get_db_override():
        yield db_session

    app.dependency_overrides[get_db] = _get_db_override
    rate_limit._falhas.clear()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture()
def usuario_legado(db_session) -> Usuario:
    """Linha antiga, do sistema legado, com senha em texto plano."""
    usuario = Usuario(login="joana", nome="Joana Antiga", perfil="Geral", senha="123456")
    db_session.add(usuario)
    db_session.commit()
    db_session.refresh(usuario)
    return usuario


@pytest.fixture()
def usuario_assistente(db_session) -> Usuario:
    """Usuário do CAAF com perfil Assistente Social."""
    usuario = Usuario(caaf_id=1, nome="Joana Assistente Social", perfil="assistente_social")
    db_session.add(usuario)
    db_session.commit()
    db_session.refresh(usuario)
    return usuario


@pytest.fixture()
def local_casa(db_session) -> MaterialLocal:
    """`MaterialLocal` padrão usado nos testes de materiais/empréstimos —
    equivalente ao "Casa" real (ver materiais_locais/models.py)."""
    local = MaterialLocal(nome="Casa")
    db_session.add(local)
    db_session.commit()
    db_session.refresh(local)
    return local


@pytest.fixture()
def usuario_geral(db_session) -> Usuario:
    """Usuário do CAAF com perfil Geral."""
    usuario = Usuario(caaf_id=2, nome="Carlos Coordenador", perfil="geral")
    db_session.add(usuario)
    db_session.commit()
    db_session.refresh(usuario)
    return usuario


@pytest.fixture(autouse=True)
def pessoas_caaf(monkeypatch) -> PessoasDoCaaf:
    caaf = PessoasDoCaaf()
    monkeypatch.setattr(pessoa_caaf.httpx, "request", caaf.request)
    return caaf
