import io
import os
import sys
from contextlib import nullcontext
from datetime import date

import pytest
from PIL import Image

from app.features.pessoas.models import Pessoa
from app.scripts import importar_fotos


@pytest.fixture()
def rodar(db_session, monkeypatch, tmp_path, capsys):
    for id_ in (1, 2, 3, 4):
        db_session.add(
            Pessoa(
                id=id_,
                nome=f"Pessoa {id_}",
                data_nascimento=date(1990, 1, 1),
                data_cadastro=date(2026, 1, 1),
                foto=b"atual" if id_ == 4 else None,
            )
        )
    db_session.commit()
    monkeypatch.setattr(importar_fotos, "SessionLocal", lambda: nullcontext(db_session))

    def executar(*opcoes: str) -> str:
        monkeypatch.setattr(sys, "argv", ["importar_fotos", str(tmp_path), *opcoes])
        importar_fotos.main()
        db_session.expire_all()
        return capsys.readouterr().out

    return executar


def _foto(db_session, id_: int) -> Image.Image:
    pessoa = db_session.get(Pessoa, id_)
    assert pessoa.foto_content_type == "image/jpeg"
    imagem = Image.open(io.BytesIO(pessoa.foto))
    assert imagem.format == "JPEG"
    return imagem


def test_bmp_jpg_e_o_que_fica_de_fora(rodar, db_session, tmp_path):
    Image.new("RGB", (40, 30), "red").save(tmp_path / "1.bmp")
    Image.new("RGB", (4000, 3000), "blue").save(tmp_path / "2.JPG", format="JPEG")
    (tmp_path / "3.jpeg").write_bytes(b"estragado")
    for nome in ("4.jpg", "99.jpg", "maria.jpg"):
        Image.new("RGB", (10, 10)).save(tmp_path / nome)
    (tmp_path / "Thumbs.db").write_bytes(b"")

    ensaio = rodar()
    assert "2 foto(s) seriam importada(s); 1 já existia(m); 1 sem pessoa" in ensaio
    assert db_session.get(Pessoa, 1).foto is None

    saida = rodar("--confirmar")
    assert "2 foto(s) importada(s)" in saida
    assert "1 ilegível(is); 2 com outro nome ou formato" in saida
    assert "maria.jpg" in saida
    assert _foto(db_session, 1).size == (40, 30)
    assert _foto(db_session, 2).size == (1600, 1200)
    assert db_session.get(Pessoa, 3).foto is None
    assert db_session.get(Pessoa, 4).foto == b"atual"


def test_com_dois_arquivos_vale_o_mais_recente(rodar, db_session, tmp_path):
    for nome, lado, quando in (
        ("1.bmp", 10, 1_000),
        ("1.jpg", 20, 2_000),
        ("2.bmp", 10, 2_000),
        ("2.jpg", 20, 1_000),
    ):
        Image.new("RGB", (lado, lado)).save(tmp_path / nome)
        os.utime(tmp_path / nome, (quando, quando))
    rodar("--confirmar")
    assert [_foto(db_session, i).width for i in (1, 2)] == [20, 10]


def test_foto_de_celular_fica_em_pe(rodar, db_session, tmp_path):
    exif = Image.Exif()
    exif[0x0112] = 6  # girada 90 graus
    Image.new("RGB", (40, 30)).save(tmp_path / "1.jpg", exif=exif)
    rodar("--confirmar")
    assert _foto(db_session, 1).size == (30, 40)
