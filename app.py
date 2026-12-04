import os
import shutil
import uuid
from pathlib import Path

import pandas as pd
import streamlit as st

from agente import criar_agente, conversar
from ferramentas import carregar_avaliacoes

st.set_page_config(page_title="Avaliador de Códigos", page_icon="📝", layout="wide")

if not os.getenv("GROQ_API_KEY"):
    st.error("GROQ_API_KEY não configurada. Crie o arquivo .env (local) ou a variável de ambiente no Render.")
    st.stop()

# texto que aparece enquanto o agente usa cada tool
ACOES = {
    "listar_arquivos": "Listando arquivos",
    "consultar_atividade": "Lendo a atividade {arquivo}",
    "ler_solucao": "Lendo {arquivo}",
    "verificar_sintaxe": "Verificando a sintaxe de {arquivo}",
    "avaliar_submissao": "Avaliando {arquivo}",
    "consultar_avaliacoes": "Consultando avaliações",
    "relatorio_turma": "Montando o relatório da turma",
}


# o agente e criado uma vez so e fica em cache
@st.cache_resource
def carregar_agente():
    return criar_agente()


def descrever(nome, args):
    texto = ACOES.get(nome, nome)
    return texto.format(arquivo=args.get("arquivo", "")).strip()


def rotulo(acoes):
    return "1 ação" if len(acoes) == 1 else f"{len(acoes)} ações"


def salvar_upload(arquivo, destino):
    # tenta utf-8 e se nao der usa latin-1 (arquivo salvo no bloco de notas antigo do windows)
    conteudo = arquivo.getvalue()
    try:
        texto = conteudo.decode("utf-8")
    except UnicodeDecodeError:
        texto = conteudo.decode("latin-1")
    (destino / Path(arquivo.name).name).write_text(texto, encoding="utf-8")


agente = carregar_agente()

# ----------------- sessao -----------------
# cada aba do navegador ganha um id e uma pasta propria, assim um usuario nao ve os arquivos do outro

if "sessao" not in st.session_state:
    st.session_state.sessao = str(uuid.uuid4())
    st.session_state.mensagens = []
    st.session_state.uploads = 0  # muda a key dos uploaders pra limpar eles

pasta = Path("trabalhos") / st.session_state.sessao
pasta_atividades = pasta / "atividades"
pasta_submissoes = pasta / "submissoes"
pasta_atividades.mkdir(parents=True, exist_ok=True)
pasta_submissoes.mkdir(parents=True, exist_ok=True)

# ----------------- barra lateral -----------------

with st.sidebar:
    st.header("Arquivos")

    rubricas = st.file_uploader(
        "Atividade (enunciado e rubrica)", type=["txt"],
        accept_multiple_files=True, key=f"rubricas{st.session_state.uploads}",
    )
    codigos = st.file_uploader(
        "Códigos dos alunos", type=["py"],
        accept_multiple_files=True, key=f"codigos{st.session_state.uploads}",
    )

    for arquivo in rubricas or []:
        salvar_upload(arquivo, pasta_atividades)
    for arquivo in codigos or []:
        salvar_upload(arquivo, pasta_submissoes)

    if st.button("Usar exemplo da aula", width="stretch"):
        for arquivo in Path("exemplo").iterdir():
            destino = pasta_atividades if arquivo.suffix == ".txt" else pasta_submissoes
            shutil.copy(arquivo, destino / arquivo.name)

    if st.button("Limpar tudo", width="stretch"):
        shutil.rmtree(pasta, ignore_errors=True)
        st.session_state.sessao = str(uuid.uuid4())
        st.session_state.mensagens = []
        st.session_state.uploads += 1
        st.rerun()

    atividades = sorted(a.name for a in pasta_atividades.glob("*.txt"))
    submissoes = sorted(s.name for s in pasta_submissoes.glob("*.py"))

    st.divider()
    st.caption(f"Atividades ({len(atividades)})")
    st.markdown("\n".join(f"- `{a}`" for a in atividades) or "nenhuma")
    st.caption(f"Submissões ({len(submissoes)})")
    st.markdown("\n".join(f"- `{s}`" for s in submissoes) or "nenhuma")

# ----------------- tela principal -----------------

st.title("Avaliador de Códigos")
st.caption("Envie a rubrica e os códigos da turma e converse com o agente para avaliar, tirar dúvidas e ver o resumo das notas.")

aba_conversa, aba_notas = st.tabs(["Conversa", "Notas"])

with aba_conversa:
    caixa = st.container(height=540)

    with caixa:
        if not st.session_state.mensagens:
            st.markdown(
                "Envie os arquivos na barra lateral ou clique em **Usar exemplo da aula**. Depois é só pedir, por exemplo:\n"
                "- Liste as submissões\n"
                "- Avalie o aluno102.py\n"
                "- Avalie todas as submissões\n"
                "- Por que o aluno103 perdeu pontos?\n"
                "- Como a turma foi na atividade01?"
            )

        for msg in st.session_state.mensagens:
            with st.chat_message(msg["role"]):
                if msg.get("acoes"):
                    with st.status(rotulo(msg["acoes"]), state="complete"):
                        for acao in msg["acoes"]:
                            st.write(acao)
                st.markdown(msg["content"])

    pergunta = st.chat_input("Escreva aqui...")

    if pergunta:
        st.session_state.mensagens.append({"role": "user", "content": pergunta})

        with caixa:
            with st.chat_message("user"):
                st.markdown(pergunta)

            with st.chat_message("assistant"):
                acoes = []
                status = st.status("Pensando...")
                try:
                    for tipo, valor, args in conversar(agente, pergunta, str(pasta), st.session_state.sessao):
                        if tipo == "ferramenta":
                            acao = descrever(valor, args)
                            acoes.append(acao)
                            status.write(acao)
                            status.update(label=acao + "...")
                        else:
                            resposta = valor
                    status.update(label=rotulo(acoes), state="complete", expanded=False)
                except Exception as e:
                    # normalmente e limite do groq ou chave errada. o erro completo vai pro log
                    print("Erro no agente:", e, flush=True)
                    status.update(label="Erro", state="error", expanded=False)
                    resposta = "Não consegui falar com o modelo agora. Espere alguns segundos e tente de novo."

                st.markdown(resposta)

        st.session_state.mensagens.append({"role": "assistant", "content": resposta, "acoes": acoes})

# essa aba vem depois da conversa no codigo, entao ja aparece com as notas novas
with aba_notas:
    avaliacoes = carregar_avaliacoes(pasta)

    if not avaliacoes:
        st.info("Nenhuma avaliação ainda. Peça para o agente avaliar as submissões na aba Conversa.")
    else:
        nomes = sorted({a["atividade"] for a in avaliacoes})
        atividade = st.selectbox("Atividade", nomes) if len(nomes) > 1 else nomes[0]
        lista = [a for a in avaliacoes if a["atividade"] == atividade]
        notas = [a["nota"] for a in lista]

        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Avaliados", f"{len(lista)} de {len(submissoes)}")
        c2.metric("Média", f"{sum(notas) / len(notas):.1f}")
        c3.metric("Maior nota", max(notas))
        c4.metric("Menor nota", min(notas))

        tabela = pd.DataFrame(lista)[["arquivo", "nota", "feedback", "data"]].sort_values("arquivo")
        st.dataframe(
            tabela,
            hide_index=True,
            width="stretch",
            column_config={
                "arquivo": "Arquivo",
                "nota": st.column_config.ProgressColumn("Nota", min_value=0, max_value=10, format="%.1f"),
                "feedback": st.column_config.TextColumn("Feedback", width="large"),
                "data": "Avaliado em",
            },
        )

        # utf-8-sig pro excel abrir com acento certo
        st.download_button(
            "Baixar notas (CSV)",
            tabela.to_csv(index=False).encode("utf-8-sig"),
            file_name=f"notas_{atividade.removesuffix('.txt')}.csv",
            mime="text/csv",
        )

        st.subheader("Detalhes por aluno")
        for a in sorted(lista, key=lambda a: a["arquivo"]):
            with st.expander(f"{a['arquivo']}  ·  nota {a['nota']}"):
                esquerda, direita = st.columns(2)

                for c in a["criterios"]:
                    esquerda.markdown(f"**{c['descricao']}** · {c['pontuacao']} de {c['maximo']}")
                    esquerda.caption(c["justificativa"])
                esquerda.info(a["feedback"])

                codigo = pasta_submissoes / a["arquivo"]
                if codigo.exists():
                    direita.code(codigo.read_text(encoding="utf-8"), language="python")