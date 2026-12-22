from datetime import datetime
from typing import Literal

from pydantic import BaseModel

# Escolhe o ícone e a cor na tela do CAAF, e serve de filtro.
Tipo = Literal["estadia", "emprestimo"]


class AtividadeResponse(BaseModel):
    """Mesmo formato em todos os setores: o CAAF junta as listas na tela inicial.

    Não acrescente nome de pessoa nem texto livre. A tela do CAAF pode mostrar
    doações ao lado, e atendidos e doadores não são cruzados.
    """

    quando: datetime
    acao: str
    autor: str
    tipo: Tipo
    # Caminho no frontend do setor para abrir o registro.
    caminho: str
