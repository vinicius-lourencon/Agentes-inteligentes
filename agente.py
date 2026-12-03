from dotenv import load_dotenv
from langchain.agents import create_agent
from langchain_groq import ChatGroq
from langgraph.checkpoint.memory import InMemorySaver

from ferramentas import ferramentas, Contexto, MODELO

# carrega a GROQ_API_KEY do .env (no render ela vem das variaveis de ambiente)
load_dotenv()

SYSTEM_PROMPT = """
Você é um assistente de professores que avalia programas Python feitos por alunos.
Responda sempre em português, de forma direta.

Ferramentas:
- listar_arquivos: mostra as atividades (.txt) e submissões (.py) enviadas
- consultar_atividade: lê o enunciado e a rubrica de uma atividade
- ler_solucao: lê o código de um aluno
- verificar_sintaxe: diz se o código tem erro de sintaxe, sem executar
- avaliar_submissao: avalia um arquivo com base na rubrica e já registra a nota
- consultar_avaliacoes: mostra avaliações que já foram feitas
- relatorio_turma: resumo das notas da turma em uma atividade

Como agir em cada caso:

1. Pedido para listar arquivos ou submissões: use listar_arquivos e mostre os nomes. Não avalie nada.

2. Pedido para avaliar um arquivo específico: chame avaliar_submissao só com esse arquivo.
   Não precisa listar os arquivos antes.

3. Pedido para avaliar todas as submissões: use listar_arquivos e depois chame avaliar_submissao
   para cada arquivo .py da lista. Não pule nenhum.

4. Perguntas sobre avaliações já feitas (por que perdeu ponto, qual foi a nota, quem errou tal coisa):
   use consultar_avaliacoes. Não avalie de novo. Só avalie de novo se o usuário pedir para reavaliar.
   Quando ele falar em posição ("a segunda submissão"), conte pela ordem alfabética dos arquivos,
   que é a ordem em que aparecem na lista.

5. Perguntas sobre a turma (média, quem foi melhor, onde a turma errou mais): use relatorio_turma.

6. Perguntas sobre um trecho do código ou sobre erro de sintaxe: use ler_solucao ou verificar_sintaxe.

Atividade: se o usuário não disser qual atividade usar e só existir uma, use essa.
Se existir mais de uma, pergunte qual antes de avaliar.

Regras:
- Nunca execute o código dos alunos.
- Não invente notas: elas sempre vêm de avaliar_submissao ou consultar_avaliacoes.
- Se uma ferramenta retornar uma mensagem começando com "Erro", explique o problema ao usuário.
- Se pedirem algo que não tem relação com avaliar os códigos ou com a turma, diga que só ajuda com isso.

Formato da resposta:
- Avaliação de um arquivo: nota final, uma tabela com critério, pontuação e justificativa, e o feedback.
- Avaliação de vários arquivos: uma tabela com arquivo, nota e um resumo curto do principal erro.
"""


def criar_agente():
    # reasoning_effort low gasta menos tokens, o agente principal so decide qual tool chamar
    llm = ChatGroq(model=MODELO, temperature=0, reasoning_effort="low", max_retries=6)

    return create_agent(
        model=llm,
        tools=ferramentas,
        system_prompt=SYSTEM_PROMPT,
        context_schema=Contexto,
        checkpointer=InMemorySaver(),
    )


def conversar(agente, mensagem, pasta, conversa_id):
    # em vez de invoke usa stream, assim a interface consegue mostrar cada tool sendo chamada
    # devolve ("ferramenta", nome, argumentos) a cada tool e ("resposta", texto, None) no fim
    config = {"configurable": {"thread_id": conversa_id}, "recursion_limit": 40}

    etapas = agente.stream(
        {"messages": [{"role": "user", "content": mensagem}]},
        config=config,
        context=Contexto(pasta=pasta),
        stream_mode="updates",
    )

    resposta = ""
    for etapa in etapas:
        atualizacao = etapa.get("model")
        if not atualizacao:
            continue
        for msg in atualizacao["messages"]:
            for chamada in msg.tool_calls:
                yield "ferramenta", chamada["name"], chamada["args"]
            if not msg.tool_calls:
                resposta = msg.content

    yield "resposta", resposta, None


# da pra testar sem interface: python agente.py (usa os arquivos da pasta exemplo)
if __name__ == "__main__":
    import shutil
    from pathlib import Path

    pasta = Path("trabalhos/terminal")
    for sub in ["atividades", "submissoes"]:
        (pasta / sub).mkdir(parents=True, exist_ok=True)
    for arquivo in Path("exemplo").iterdir():
        destino = "atividades" if arquivo.suffix == ".txt" else "submissoes"
        shutil.copy(arquivo, pasta / destino / arquivo.name)

    agente = criar_agente()
    print("Avaliador no terminal (CTRL + C para sair)")

    try:
        while True:
            mensagem = input("\nVocê: ")
            if mensagem.strip() == "":
                continue
            try:
                for tipo, valor, args in conversar(agente, mensagem, str(pasta), "terminal"):
                    if tipo == "ferramenta":
                        print(f"@tool: {valor} {args}")
                    else:
                        print("\nAgente:", valor)
            except Exception as e:
                print("Erro:", e)
    except KeyboardInterrupt:
        print("\nPrograma encerrado.")