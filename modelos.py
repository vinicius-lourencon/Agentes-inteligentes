from pydantic import BaseModel, Field


# mesma ideia dos modelos da aula, mas agora com o maximo de cada criterio
# pra dar pra conferir se a nota nao passou do limite da rubrica
class Criterio(BaseModel):
    descricao: str = Field(description="Nome do critério da rubrica")
    maximo: float = Field(ge=0, description="Pontuação máxima do critério segundo a rubrica")
    pontuacao: float = Field(ge=0, description="Pontuação atribuída ao critério")
    justificativa: str = Field(description="Justificativa curta e objetiva da pontuação")


# o arquivo, a atividade e a nota final sao preenchidos pelo codigo, nao pelo modelo
class Avaliacao(BaseModel):
    criterios: list[Criterio]
    feedback: str = Field(description="Feedback curto para o aluno: o que acertou e o que precisa corrigir")