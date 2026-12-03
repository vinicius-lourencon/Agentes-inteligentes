import ast
from dataclasses import dataclass
from pathlib import Path

from langchain.tools import tool, ToolRuntime


# cada pessoa que abre o site tem uma pasta propria (submissoes, atividades e avaliacoes.json)
# o caminho chega nas tools pelo runtime, o modelo nao escolhe a pasta
@dataclass
class Contexto:
    pasta: str


# ----------------- funcoes auxiliares -----------------

def caminho_seguro(pasta, subpasta, arquivo, extensao):
    # igual a tool da aula: impede ler arquivo fora da pasta (ex: ../../.env)
    base = (Path(pasta) / subpasta).resolve()
    caminho = (base / arquivo).resolve()
    if caminho.parent != base or caminho.suffix.lower() != extensao:
        return None
    return caminho


def checar_sintaxe(codigo):
    # ast.parse so monta a arvore do codigo, nao executa nada
    try:
        ast.parse(codigo)
        return None
    except SyntaxError as e:
        return f"linha {e.lineno}: {e.msg}"


# ----------------- tools -----------------

@tool
def listar_arquivos(runtime: ToolRuntime[Contexto]) -> str:
    """Lista as atividades (.txt com enunciado e rubrica) e as submissões dos alunos (.py) que foram enviadas."""
    pasta = Path(runtime.context.pasta)
    atividades = sorted(a.name for a in (pasta / "atividades").glob("*.txt"))
    submissoes = sorted(s.name for s in (pasta / "submissoes").glob("*.py"))

    return (
        f"Atividades: {', '.join(atividades) or 'nenhuma'}\n"
        f"Submissões: {', '.join(submissoes) or 'nenhuma'}"
    )


@tool
def consultar_atividade(arquivo: str, runtime: ToolRuntime[Contexto]) -> str:
    """Lê o enunciado e os critérios de avaliação de uma atividade (arquivo .txt)."""
    caminho = caminho_seguro(runtime.context.pasta, "atividades", arquivo, ".txt")
    if not caminho:
        return "Erro: arquivo não permitido. A atividade precisa ser um .txt."
    if not caminho.is_file():
        return f"Erro: atividade {arquivo} não encontrada."
    return caminho.read_text(encoding="utf-8")


@tool
def ler_solucao(arquivo: str, runtime: ToolRuntime[Contexto]) -> str:
    """Lê o código-fonte enviado por um aluno (arquivo .py). Use para mostrar ou comentar o código."""
    caminho = caminho_seguro(runtime.context.pasta, "submissoes", arquivo, ".py")
    if not caminho:
        return "Erro: arquivo não permitido. A submissão precisa ser um .py."
    if not caminho.is_file():
        return f"Erro: submissão {arquivo} não encontrada."
    return caminho.read_text(encoding="utf-8")


@tool
def verificar_sintaxe(arquivo: str, runtime: ToolRuntime[Contexto]) -> str:
    """
    Verifica se o código de um aluno tem erro de sintaxe, sem executar o código.
    Também informa o número de linhas e quais funções o código chama.
    """
    caminho = caminho_seguro(runtime.context.pasta, "submissoes", arquivo, ".py")
    if not caminho or not caminho.is_file():
        return f"Erro: submissão {arquivo} não encontrada."

    codigo = caminho.read_text(encoding="utf-8")
    erro = checar_sintaxe(codigo)
    linhas = len(codigo.strip().splitlines())

    if erro:
        return f"{arquivo}: erro de sintaxe na {erro}. O programa não roda. ({linhas} linhas)"

    # pega o nome das funcoes chamadas (input, float, print...) andando pela arvore do codigo
    chamadas = set()
    for no in ast.walk(ast.parse(codigo)):
        if isinstance(no, ast.Call) and isinstance(no.func, ast.Name):
            chamadas.add(no.func.id)

    return f"{arquivo}: sintaxe ok. {linhas} linhas. Funções chamadas: {', '.join(sorted(chamadas)) or 'nenhuma'}."


ferramentas = [
    listar_arquivos,
    consultar_atividade,
    ler_solucao,
    verificar_sintaxe,
]