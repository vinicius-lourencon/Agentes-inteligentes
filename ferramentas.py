import ast
import json
import os
import threading
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from langchain.tools import tool, ToolRuntime
from langchain_groq import ChatGroq

from modelos import Avaliacao

load_dotenv()

# da pra trocar o modelo pela variavel GROQ_MODEL sem mexer no codigo
MODELO = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")


# cada pessoa que abre o site tem uma pasta propria (submissoes, atividades e avaliacoes.json)
# o caminho chega nas tools pelo runtime, o modelo nao escolhe a pasta
@dataclass
class Contexto:
    pasta: str


# o agente pode chamar varias tools ao mesmo tempo, entao uso trava pra nao estragar o json
# e pra fazer uma avaliacao por vez (o groq gratis tem limite de tokens por minuto)
trava_arquivo = threading.Lock()
trava_modelo = threading.Lock()


PROMPT_AVALIADOR = """
Você é um avaliador de programas Python feitos por alunos. Responda em português.
Você recebe o enunciado com a rubrica, o código do aluno e o resultado da verificação de sintaxe.

Regras:
- Nunca execute o código, só leia e analise.
- Crie um item para cada critério da rubrica, com o nome do critério, a pontuação máxima dele
  e a pontuação dada. Não passe do máximo.
- Pode dar nota parcial se o critério foi atendido em parte.
- Justifique cada critério de forma curta, dizendo o que está errado no código quando tiver desconto.
- Não tire ponto por diferença de estilo (nome de variável, texto do input, mensagens extras etc).
- Preste atenção em erros como: ordem das operações (a + b / 2 não é média),
  usar > no lugar de >=, usar int quando o valor pode ter casa decimal.
- Se tiver erro de sintaxe, o programa não roda. Desconte no critério da parte que tem o erro
  e na exibição do resultado, mas continue pontuando normalmente as partes que estão corretas.
  Cite o erro na justificativa.
- O feedback deve ser curto, falando o que o aluno acertou e o que precisa corrigir.
"""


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


def carregar_avaliacoes(pasta):
    arquivo = Path(pasta) / "avaliacoes.json"
    if not arquivo.exists():
        return []
    return json.loads(arquivo.read_text(encoding="utf-8"))


def salvar_avaliacao(pasta, avaliacao):
    with trava_arquivo:
        # se o arquivo ja foi avaliado nessa atividade, substitui (nao duplica)
        avaliacoes = [
            a for a in carregar_avaliacoes(pasta)
            if not (a["arquivo"] == avaliacao["arquivo"] and a["atividade"] == avaliacao["atividade"])
        ]
        avaliacoes.append(avaliacao)
        texto = json.dumps(avaliacoes, ensure_ascii=False, indent=2)
        (Path(pasta) / "avaliacoes.json").write_text(texto, encoding="utf-8")


def formatar(avaliacao):
    linhas = [f"{avaliacao['arquivo']} ({avaliacao['atividade']}) - nota {avaliacao['nota']}"]
    for c in avaliacao["criterios"]:
        linhas.append(f"- {c['descricao']}: {c['pontuacao']}/{c['maximo']} - {c['justificativa']}")
    linhas.append(f"Feedback: {avaliacao['feedback']}")
    return "\n".join(linhas)


@lru_cache
def modelo_avaliador():
    # criado so quando precisa. with_structured_output obriga a resposta a seguir o modelo Avaliacao
    # json_schema usa o structured output do proprio groq, que funciona melhor com o gpt-oss
    llm = ChatGroq(model=MODELO, temperature=0, max_retries=6)
    return llm.with_structured_output(Avaliacao, method="json_schema")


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


@tool
def avaliar_submissao(arquivo: str, atividade: str, runtime: ToolRuntime[Contexto]) -> str:
    """
    Avalia o código de um aluno (.py) com base na rubrica da atividade (.txt) e registra o resultado.
    Retorna a nota, a pontuação de cada critério com justificativa e o feedback.
    Se o arquivo já tinha sido avaliado nessa atividade, a avaliação antiga é substituída.
    """
    pasta = runtime.context.pasta

    caminho_codigo = caminho_seguro(pasta, "submissoes", arquivo, ".py")
    if not caminho_codigo or not caminho_codigo.is_file():
        return f"Erro: submissão {arquivo} não encontrada."

    caminho_atividade = caminho_seguro(pasta, "atividades", atividade, ".txt")
    if not caminho_atividade or not caminho_atividade.is_file():
        return f"Erro: atividade {atividade} não encontrada."

    codigo = caminho_codigo.read_text(encoding="utf-8")
    rubrica = caminho_atividade.read_text(encoding="utf-8")
    sintaxe = checar_sintaxe(codigo)

    mensagem = (
        f"ENUNCIADO E RUBRICA:\n{rubrica}\n\n"
        f"CÓDIGO DO ALUNO ({arquivo}):\n{codigo}\n\n"
        f"VERIFICAÇÃO DE SINTAXE: {'erro na ' + sintaxe if sintaxe else 'sem erros'}"
    )
    # chamada separada so pra avaliar, com pouco texto. se o agente principal avaliasse
    # direto, o historico da conversa crescia e estourava o limite do groq.
    # se falhar tenta mais uma vez antes de desistir
    resultado = None
    for tentativa in range(2):
        try:
            with trava_modelo:
                resultado = modelo_avaliador().invoke([("system", PROMPT_AVALIADOR), ("user", mensagem)])
            break
        except Exception as e:
            # flush pra aparecer na hora no log do render
            print("Erro ao avaliar", arquivo, e, flush=True)

    if resultado is None:
        return f"Erro: não foi possível avaliar {arquivo} agora. Tente novamente em alguns segundos."
    # nao confio 100% no modelo: corta pontuacao acima do maximo e eu mesmo somo a nota
    criterios = []
    for c in resultado.criterios:
        criterios.append({
            "descricao": c.descricao,
            "maximo": c.maximo,
            "pontuacao": min(c.pontuacao, c.maximo),
            "justificativa": c.justificativa,
        })
    nota = round(min(sum(c["pontuacao"] for c in criterios), 10), 2)

    avaliacao = {
        "arquivo": arquivo,
        "atividade": atividade,
        "nota": nota,
        "criterios": criterios,
        "feedback": resultado.feedback,
        # fuso fixo pq o servidor do render fica em UTC
        "data": datetime.now(ZoneInfo("America/Cuiaba")).strftime("%d/%m/%Y %H:%M"),
    }
    salvar_avaliacao(pasta, avaliacao)

    return formatar(avaliacao)


@tool
def consultar_avaliacoes(
    runtime: ToolRuntime[Contexto],
    arquivo: Optional[str] = None,
    atividade: Optional[str] = None,
) -> str:
    """
    Consulta as avaliações já registradas, com nota, critérios e feedback, em ordem alfabética de arquivo.
    Filtros opcionais: arquivo (.py) e atividade (.txt). Use para responder perguntas sobre
    avaliações anteriores sem avaliar de novo.
    """
    avaliacoes = carregar_avaliacoes(runtime.context.pasta)

    if arquivo:
        avaliacoes = [a for a in avaliacoes if a["arquivo"] == arquivo]
    if atividade:
        avaliacoes = [a for a in avaliacoes if a["atividade"] == atividade]

    if not avaliacoes:
        return "Nenhuma avaliação encontrada."

    # ordena pelo nome pq as avaliacoes em paralelo terminam em ordem aleatoria
    avaliacoes.sort(key=lambda a: (a["atividade"], a["arquivo"]))
    return "\n\n".join(formatar(a) for a in avaliacoes)


@tool
def relatorio_turma(atividade: str, runtime: ToolRuntime[Contexto]) -> str:
    """
    Gera um resumo da turma em uma atividade (.txt): média, maior e menor nota,
    quantos tiveram nota 6 ou mais, aproveitamento por critério e quem ainda não foi avaliado.
    """
    pasta = Path(runtime.context.pasta)
    avaliacoes = [a for a in carregar_avaliacoes(pasta) if a["atividade"] == atividade]

    if not avaliacoes:
        return f"Nenhuma avaliação registrada para {atividade}."

    notas = [a["nota"] for a in avaliacoes]
    maior = max(avaliacoes, key=lambda a: a["nota"])
    menor = min(avaliacoes, key=lambda a: a["nota"])
    acima_de_6 = len([n for n in notas if n >= 6])

    linhas = [
        f"Atividade {atividade}: {len(notas)} avaliados",
        f"Média: {sum(notas) / len(notas):.2f}",
        f"Maior nota: {maior['nota']} ({maior['arquivo']})",
        f"Menor nota: {menor['nota']} ({menor['arquivo']})",
        f"Nota 6 ou mais: {acima_de_6} de {len(notas)}",
        "Aproveitamento por critério:",
    ]

    # soma pontos e maximos de cada criterio pra ver onde a turma foi pior
    pontos = {}
    for a in avaliacoes:
        for c in a["criterios"]:
            feito, total = pontos.get(c["descricao"], (0, 0))
            pontos[c["descricao"]] = (feito + c["pontuacao"], total + c["maximo"])

    for descricao, (feito, total) in pontos.items():
        porcentagem = feito / total * 100 if total else 0
        linhas.append(f"- {descricao}: {porcentagem:.0f}%")

    avaliados = {a["arquivo"] for a in avaliacoes}
    faltando = sorted(s.name for s in (pasta / "submissoes").glob("*.py") if s.name not in avaliados)
    if faltando:
        linhas.append(f"Ainda não avaliados: {', '.join(faltando)}")

    return "\n".join(linhas)


ferramentas = [
    listar_arquivos,
    consultar_atividade,
    ler_solucao,
    verificar_sintaxe,
    avaliar_submissao,
    consultar_avaliacoes,
    relatorio_turma,
]