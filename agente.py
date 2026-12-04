from dotenv import load_dotenv
from langchain.agents import create_agent
from groq import BadRequestError
from langchain.agents.middleware import before_model, wrap_model_call 
from langchain_core.messages import RemoveMessage, trim_messages  
from langchain_core.messages.utils import count_tokens_approximately  
from langchain_groq import ChatGroq
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph.message import REMOVE_ALL_MESSAGES  

from ferramentas import ferramentas, Contexto, MODELO

# carrega a GROQ_API_KEY do .env (no render ela vem das variaveis de ambiente)
load_dotenv()

# tamanho maximo (aproximado, em tokens) do historico mandado pro modelo
LIMITE_HISTORICO = 3000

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
   para cada arquivo .py da lista, todas de uma vez na mesma resposta. Não pule nenhum.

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
- Se avaliar_submissao der erro para algum arquivo, não coloque nota para ele. Diga que a avaliação
  desse arquivo falhou e que dá para pedir para avaliar só ele de novo.
- Se uma ferramenta retornar uma mensagem começando com "Erro", explique o problema ao usuário.
- Se pedirem algo que não tem relação com avaliar os códigos ou com a turma, diga que só ajuda com isso.

Formato da resposta:
- Avaliação de um arquivo: nota final, uma tabela com critério, pontuação e justificativa, e o feedback.
- Avaliação de vários arquivos: uma tabela com arquivo, nota e um resumo curto do principal erro.
- Avaliação de vários arquivos: uma tabela com arquivo, nota e um resumo curto do principal erro.
  Os detalhes de cada aluno ficam na aba Notas, então não repita tudo.
"""

# o groq gratuito aceita poucos tokens por minuto, entao antes de cada chamada do modelo
# o historico e cortado e so as mensagens mais recentes vao junto.
# nao perde nada importante pq as avaliacoes ficam salvas e o agente consulta com consultar_avaliacoes
@before_model
def cortar_historico(state, runtime):
    mensagens = state["messages"]
    if count_tokens_approximately(mensagens) <= LIMITE_HISTORICO:
        return None

    cortadas = trim_messages(
        mensagens,
        strategy="last",
        token_counter=count_tokens_approximately,
        max_tokens=LIMITE_HISTORICO,
        start_on="human",
    )

    # se so a pergunta atual ja passa do limite, mantem ela inteira (senao o modelo fica sem nada)
    if not cortadas:
        ultima_pergunta = max(i for i, m in enumerate(mensagens) if m.type == "human")
        cortadas = mensagens[ultima_pergunta:]

    return {"messages": [RemoveMessage(id=REMOVE_ALL_MESSAGES), *cortadas]}

def criar_agente():
    # reasoning_effort low gasta menos tokens, o agente principal so decide qual tool chamar
    llm = ChatGroq(model=MODELO, temperature=0, reasoning_effort="low", max_retries=6)

    # copia com um pouco de temperatura, so usada quando a chamada de tool vem quebrada
    # (com temperature 0 ele tende a gerar o mesmo json quebrado de novo)
    llm_reserva = ChatGroq(model=MODELO, temperature=0.4, reasoning_effort="low", max_retries=6)

    # as vezes o gpt-oss gera a chamada da tool com o json quebrado e o groq devolve
    # erro 400 (tool_use_failed). isso derrubava o "avalie todas" no meio, entao tenta de novo
    @wrap_model_call
    def repetir_tool_quebrada(request, handler):
        for tentativa in range(3):
            try:
                if tentativa == 0:
                    return handler(request)
                return handler(request.override(model=llm_reserva))
            except BadRequestError as e:
                if "tool_use_failed" not in str(e) or tentativa == 2:
                    raise
                print("Chamada de tool veio quebrada, tentando de novo...", flush=True)

    return create_agent(
        model=llm,
        tools=ferramentas,
        system_prompt=SYSTEM_PROMPT,
        middleware=[cortar_historico, repetir_tool_quebrada],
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