# Avaliador de Códigos

Agente para correção de exercícios de programação em Python. O professor envia o enunciado com a rubrica (`.txt`) e os códigos dos alunos (`.py`) e interage com o agente em linguagem natural para avaliar as submissões, consultar notas e ver o desempenho da turma.

O projeto é uma evolução do agente avaliador desenvolvido em aula, que rodava no terminal com arquivos fixos. Esta versão adiciona interface web, upload de arquivos, verificação de sintaxe, histórico de avaliações, relatório da turma e deploy.

Projeto final da disciplina de Agentes Inteligentes - TADS.

**Aplicação:** https://agentes-inteligentes-n7o8.onrender.com

**Tutorial completo:** [TUTORIAL.md](TUTORIAL.md)

## Funcionalidades

- Upload de rubricas e códigos pela interface (ou carga dos arquivos de exemplo da aula).
- Avaliação de uma submissão específica ou de todas, com pontuação por critério, justificativa e feedback.
- Verificação de sintaxe por análise estática (`ast`), sem executar o código dos alunos.
- Consulta de avaliações anteriores sem reavaliar.
- Relatório da turma: média, maior e menor nota, aproveitamento por critério e submissões pendentes.
- Aba de notas com tabela, detalhes por aluno e exportação em CSV.

## Tecnologias

| Item | Uso |
|---|---|
| Python 3.11+ | linguagem |
| LangChain 1.x (`create_agent`) | agente, tools e middlewares |
| LangGraph (`InMemorySaver`) | memória da conversa |
| Groq (`openai/gpt-oss-120b`) | modelo de linguagem |
| Pydantic | saída estruturada da avaliação |
| Streamlit | interface |
| Render | hospedagem |

## Arquitetura

```text
Streamlit (app.py)
   |
   v
Agente (agente.py) -- create_agent + gpt-oss-120b
   |   middlewares: cortar_historico, repetir_tool_quebrada
   v
Tools (ferramentas.py)
   |-- listar_arquivos, consultar_atividade, ler_solucao, verificar_sintaxe
   |-- avaliar_submissao --> chamada separada ao modelo com saída estruturada (Avaliacao)
   |-- consultar_avaliacoes, relatorio_turma
   v
trabalhos/<sessao>/  (atividades/, submissoes/, avaliacoes.json)
```

Cada sessão do navegador tem uma pasta própria. O caminho dessa pasta é passado às tools pelo `ToolRuntime` (contexto do agente), então o modelo não escolhe a pasta e uma sessão não acessa os arquivos de outra.

## Tools

| Tool | Descrição |
|---|---|
| `listar_arquivos` | Lista atividades e submissões enviadas. |
| `consultar_atividade` | Lê o enunciado e a rubrica. |
| `ler_solucao` | Lê o código de um aluno. |
| `verificar_sintaxe` | Verifica erro de sintaxe e lista as funções chamadas, sem executar. |
| `avaliar_submissao` | Avalia uma submissão com base na rubrica e registra o resultado. |
| `consultar_avaliacoes` | Retorna avaliações já registradas. |
| `relatorio_turma` | Gera o resumo de notas da turma em uma atividade. |

## Decisões técnicas

- **Avaliação em chamada separada.** A `avaliar_submissao` chama o modelo apenas com a rubrica e o código do aluno, usando `with_structured_output(Avaliacao, method="json_schema")`. Isso mantém o histórico do agente pequeno e garante o formato da resposta.
- **Validação da nota no código.** A pontuação de cada critério é limitada ao máximo da rubrica e a nota final é calculada pela soma, não pelo modelo.
- **Corte de histórico.** O middleware `cortar_historico` (`@before_model`) mantém só as mensagens recentes (cerca de 3000 tokens) por causa do limite de tokens por minuto do plano gratuito do Groq. As avaliações ficam salvas em `avaliacoes.json`, então nada se perde.
- **Repetição em caso de tool call inválida.** O `gpt-oss` às vezes gera argumentos de tool com JSON inválido e o Groq retorna `400 tool_use_failed`. O middleware `repetir_tool_quebrada` (`@wrap_model_call`) repete a chamada até duas vezes com um modelo de temperatura 0.4.
- **Segurança.** O código dos alunos nunca é executado. As tools de leitura só aceitam arquivos dentro da pasta da sessão.

## Estrutura

```text
├── app.py              interface Streamlit
├── agente.py           criação do agente, system prompt e middlewares
├── ferramentas.py      tools e prompt do avaliador
├── modelos.py          modelos Pydantic (Criterio, Avaliacao)
├── exemplo/            atividade01.txt e submissões de teste
├── .streamlit/         configuração do Streamlit
├── requirements.txt
├── .python-version
└── .env.example
```

## Execução local

Requisitos: Python 3.11 ou superior e uma chave de API do Groq (https://console.groq.com/keys).

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Crie um arquivo `.env` na raiz (modelo em `.env.example`):

```text
GROQ_API_KEY=sua_chave
```

Executar a interface:

```powershell
streamlit run app.py
```

Executar só o agente no terminal, com os arquivos de `exemplo/`:

```powershell
python agente.py
```

## Variáveis de ambiente

| Variável | Obrigatória | Descrição |
|---|---|---|
| `GROQ_API_KEY` | sim | chave da API do Groq |
| `GROQ_MODEL` | não | modelo usado (padrão `openai/gpt-oss-120b`) |

## Deploy (Render)

Web Service com as configurações:

- Build Command: `pip install -r requirements.txt`
- Start Command: `streamlit run app.py --server.port $PORT --server.address 0.0.0.0`
- Variável de ambiente: `GROQ_API_KEY`

A versão do Python é definida pelo arquivo `.python-version`. O passo a passo está no [TUTORIAL.md](TUTORIAL.md).

## Limitações

- No plano gratuito do Render o serviço hiberna sem acesso, e o primeiro acesso depois disso pode levar cerca de 1 minuto.
- O disco do Render gratuito é temporário: arquivos enviados e notas são apagados quando o serviço reinicia. As notas podem ser exportadas em CSV.
- A avaliação da turma inteira pode demorar por causa do limite de tokens por minuto do Groq gratuito.
- A pontuação parcial é decidida pelo modelo e pode variar um pouco entre execuções.
- A avaliação é preliminar, baseada na leitura do código, e não substitui a conferência do professor.

## Integrantes

- Vinicius Antonio Lourençon
- Ryan Lopes Hadas
- Nicolas Wolf
