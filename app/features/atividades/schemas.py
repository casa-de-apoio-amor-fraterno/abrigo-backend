from datetime import datetime

from pydantic import BaseModel


class AtividadeResponse(BaseModel):
    """Mesmo formato em todos os setores: o CAAF junta as listas na tela inicial.

    Não acrescente nome de pessoa nem texto livre. A tela do CAAF pode mostrar
    doações ao lado, e atendidos e doadores não são cruzados.
    """

    quando: datetime
    acao: str
    autor: str
    # Caminho no frontend do setor para abrir o registro.
    caminho: str
