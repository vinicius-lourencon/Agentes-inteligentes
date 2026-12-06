# Tutorial - Avaliador de Codigos

## 1. O que é o projeto

O Avaliador de Codigos é um agente que ajuda o professor a corrigir exercícios de programação em Python. O professor envia o enunciado com a rubrica (.txt) e os códigos dos alunos (.py) e conversa com o agente, por exemplo:

- "Avalie todas as submissões"
- "Por que o aluno103 perdeu pontos?"
- "Como a turma foi na atividade01?"

O agente escolhe qual ferramenta usar, dá a nota por critério com justificativa, salva o resultado e mostra tudo numa aba de notas, com opção de baixar em CSV.

O projeto partiu do agente avaliador feito em aula. Aquele rodava no terminal e lia arquivos de pastas fixas. Nessa versão a gente colocou interface web, upload dos arquivos, verificacao de sintaxe, historico das avaliações, relatorio da turma e deploy.

## 2. Arquivos

```text
Agentes-inteligentes/
├── app.py              interface (Streamlit)
├── agente.py           criacao do agente e system prompt
├── ferramentas.py      as tools do agente
├── modelos.py          modelos Pydantic (Criterio e Avaliacao)
├── exemplo/            atividade01 e 4 codigos de alunos pra teste
├── .streamlit/         configuracao de tema do Streamlit
├── requirements.txt
├── .python-version     versao do Python usada no Render
├── .env.example
└── .gitignore
```

## 3. Como funciona

### Tools

| Tool | O que faz |
|---|---|
| `listar_arquivos` | lista as atividades e submissões enviadas |
| `consultar_atividade` | lê o enunciado e a rubrica |
| `ler_solucao` | lê o código de um aluno |
| `verificar_sintaxe` | verifica erro de sintaxe com `ast.parse`, sem executar o código |
| `avaliar_submissao` | avalia um código com base na rubrica e salva a nota |
| `consultar_avaliacoes` | busca avaliações que ja foram feitas |
| `relatorio_turma` | média, maior e menor nota, aproveitamento por critério e quem falta avaliar |

Assim como na aula, o código dos alunos nunca é executado. As tools que leem arquivo so aceitam arquivos de dentro da pasta da sessão (nao da pra pedir `../../.env`, por exemplo).

### Por que a avaliacao virou uma tool

Na versão da aula o próprio agente lia o código, pensava na nota e chamava `registrar_avaliacao`. Isso funcionava com 3 alunos no terminal, mas o plano gratuito do Groq tem limite de tokens por minuto e a cada aluno o histórico da conversa ficava maior. Com a turma toda, a requisição ia passar do limite e dar erro.

Entao a avaliacao foi pra dentro da tool `avaliar_submissao`. Ela faz uma chamada separada ao modelo so com a rubrica e o código daquele aluno, e usa `with_structured_output` com o modelo `Avaliacao` (do `modelos.py`) pra resposta vir sempre no mesmo formato. O agente principal so recebe o resultado pronto.

Depois que o modelo responde, a tool ainda confere: se algum critério passou do máximo da rubrica ela corta, e a nota final é a soma feita no código e nao pelo modelo.

### Corte do historico

Mesmo assim a conversa pode crescer bastante. Por isso o `agente.py` tem um middleware `@before_model` que, antes de cada chamada do modelo, deixa so as mensagens mais recentes (uns 3000 tokens). Como as avaliações ficam salvas em `avaliacoes.json`, o agente nao perde nada: se perguntarem de uma nota antiga ele usa `consultar_avaliacoes`.

### Chamada de tool com JSON quebrado

Nos testes com a interface, o "Avalie todas" parou no meio com este erro do Groq:

```text
Error code: 400 - ... 'code': 'tool_use_failed',
'failed_generation': '{"name": "avaliar_submissao", "arguments": {"arquivo": "aluno104?".?...
```

O `gpt-oss` as vezes gera os argumentos da tool com o JSON quebrado e o Groq recusa a chamada. Esse erro nao é repetido automaticamente, entao a conversa inteira caía.

Pra resolver foi criado um middleware com `@wrap_model_call` (`repetir_tool_quebrada`, no `criar_agente`). Quando vem esse erro ele tenta de novo, ate 2 vezes, usando uma copia do modelo com `temperature=0.4`, porque com temperatura 0 ele tendia a gerar a mesma coisa quebrada. Outros erros sobem direto. Tambem foi pedido no prompt pra chamar `avaliar_submissao` de todos os arquivos na mesma resposta, o que diminui o numero de chamadas ao modelo.

### Nota 0 no primeiro teste no Render

No primeiro teste com o site publicado, o aluno104 apareceu com nota 0 e o agente disse que ele "não pôde ser avaliado". Rodando local ele tinha tirado 5. O `print` de erro tambem nao apareceu no log do Render (o Python segura a saida num buffer), entao nao deu pra ver o motivo exato.

O que foi ajustado:

- os `print` de erro agora usam `flush=True`, pra aparecer na hora no log do Render;
- a `avaliar_submissao` tenta de novo uma vez se a chamada ao modelo falhar;
- o prompt do agente proibe colocar nota num arquivo cuja avaliação deu erro (antes ele "inventou" o 0);
- a regra de erro de sintaxe no prompt do avaliador ficou mais clara: desconta na parte com erro e na exibicao, mas continua pontuando o que esta certo.

Depois disso o aluno104 ficou com 5 nos testes, local e no Render.

### Cada usuario com sua pasta

Cada aba do navegador ganha um id e uma pasta em `trabalhos/<id>/`, com as atividades, as submissões e o `avaliacoes.json`. O caminho da pasta chega nas tools por `ToolRuntime` (o `Contexto` do `ferramentas.py`), entao o modelo nao escolhe a pasta e um usuario nao mexe nos arquivos de outro.

### Interface

Feita com Streamlit, tem duas abas:

- **Conversa:** chat com o agente. Enquanto ele trabalha aparece cada ação (ex: "Avaliando aluno102.py"). Pra isso o agente é chamado com `stream` em vez de `invoke`.
- **Notas:** média, maior e menor nota, tabela com todos os alunos, botão pra baixar CSV e os detalhes de cada aluno com o código do lado.

Na barra lateral ficam os uploads e o botão "Usar exemplo da aula", que carrega a atividade01 e 4 códigos de teste.

## 4. Etapas do desenvolvimento

1. Copiamos a ideia das tools da aula (`ler_solucao`, `consultar_atividade`, etc) e adaptamos pra ler da pasta de cada sessão.
2. Criamos as tools novas: `verificar_sintaxe`, `consultar_avaliacoes` e `relatorio_turma`.
3. Montamos o agente com `create_agent`, o system prompt e a memória (`InMemorySaver`).
4. Vimos que o limite do Groq gratuito nao ia aguentar avaliar a turma inteira com o histórico crescendo, entao passamos a avaliacao pra dentro de uma tool e colocamos o corte de histórico.
5. Fizemos a interface no Streamlit.
6. Testando a interface, o "Avalie todas" quebrou por causa do JSON invalido gerado pelo modelo, entao colocamos o middleware que repete a chamada.
7. Publicamos no Render.
8. No primeiro teste no Render o aluno104 ficou com nota 0, entao fizemos os ajustes da avaliacao descritos acima.

## 5. Rodando local

Precisa de Python 3.11 ou mais novo e de uma chave do Groq.

1. Clonar o repositório:

   ```powershell
   git clone https://github.com/SEU-USUARIO/Agentes-inteligentes.git
   cd Agentes-inteligentes
   ```

2. Criar e ativar o ambiente virtual:

   ```powershell
   python -m venv venv
   .\venv\Scripts\Activate.ps1
   ```

   Se o PowerShell bloquear, rodar antes: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

3. Instalar as dependências:

   ```powershell
   python -m pip install -r requirements.txt
   ```

4. Criar a chave em https://console.groq.com/keys e colocar num arquivo `.env` na pasta do projeto:

   ```text
   GROQ_API_KEY=sua_chave
   ```

5. Rodar:

   ```powershell
   streamlit run app.py
   ```

   Abre em `http://localhost:8501`. Clique em "Usar exemplo da aula" e peça pra avaliar.

Pra testar so o agente no terminal (usa os arquivos da pasta `exemplo`):

```powershell
python agente.py
```

## 6. Deploy no Render

1. Subir o projeto pro GitHub. O `.env`, a `venv` e a pasta `trabalhos` ja estao no `.gitignore`.
2. No https://render.com, entrar com o GitHub e clicar em **New > Web Service**.
3. Escolher o repositório e preencher:
   - Language: `Python 3`
   - Build Command: `pip install -r requirements.txt`
   - Start Command: `streamlit run app.py --server.port $PORT --server.address 0.0.0.0`
   - Instance Type: `Free`
   - Name: o nome que quiser (vira parte do link)
4. Em **Environment Variables** adicionar `GROQ_API_KEY` com a chave.
5. Clicar em **Deploy Web Service** e esperar terminar. O link fica no topo da página. O nosso ficou em https://agentes-inteligentes-n7o8.onrender.com

A versão do Python vem do arquivo `.python-version`. Cada `git push` na main faz um deploy novo.

## 7. Limitações

- No plano gratuito do Render o serviço dorme quando fica um tempo sem acesso. O primeiro acesso depois disso demora perto de 1 minuto.
- Os arquivos enviados e as notas ficam no disco do servidor, que no plano gratuito é apagado quando o serviço reinicia. Pra uso de verdade daria pra baixar o CSV ou trocar por um banco de dados.
- Avaliar a turma inteira pode levar um tempo por causa do limite de tokens por minuto do Groq gratuito. O cliente do Groq espera e tenta de novo sozinho, entao so demora mais.
- A nota pode variar um pouco entre uma execução e outra (ex: o aluno103 ja tirou 7 e 7,5), porque quem decide a pontuação parcial é o modelo.
- A nota é uma avaliação preliminar feita pela leitura do código. Ela nao substitui o professor rodar e conferir.

## 8. Problemas comuns

- **"GROQ_API_KEY não configurada":** falta o `.env` (local) ou a variável no Render.
- **`streamlit` não é reconhecido:** a venv nao está ativada.
- **Deploy no Render nao sobe:** conferir se o Start Command tem `--server.port $PORT --server.address 0.0.0.0`.
- **"Não consegui falar com o modelo agora":** geralmente é limite do Groq ou chave errada. O erro completo aparece no terminal ou na aba Logs do Render.
