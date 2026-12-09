"""Code copied without changes from the LLM labeling script.

Source file: scripts/06_rotula_llm.py
SHA-256 of the source file: 9368f075e342b250949c3eac33cc1dbb573a98e28b32f121edf12b695334a725

This is the code that produced the texts and prompts used in the article. The
definitions below were extracted automatically from the source file, keeping
their original order, wording and comments, which are in Portuguese. Only the
parts needed to turn a downloaded page or API response into a record, or a
record into a prompt, were kept. HTTP clients, browser automation and crawling
loops were left out.
"""
import json
import random


DIFICULDADES = ["very easy", "easy", "medium", "hard", "very hard"]


DIF_PT = {"very easy": "Muito Fácil", "easy": "Fácil", "medium": "Médio",
          "hard": "Difícil", "very hard": "Muito Difícil"}


DIF_DE_PT = {v: k for k, v in DIF_PT.items()}


def rotulos_dificuldade(idioma, traduzir):
    """Rotulos de dificuldade a oferecer, e o mapa de volta para o canonico.

    Por padrao (traduzir=False) mantemos os valores da API do Neps, que sao
    os mesmos do ouro - e o que as execucoes ja publicadas usaram, entao o
    padrao preserva a reprodutibilidade delas.

    Com --rotulos-dificuldade idioma, o prompt em portugues passa a oferecer
    rotulos em portugues. Isso importa porque a ablacao --idioma pt|en existe
    para medir o efeito da LINGUA DO PROMPT: manter o enum em ingles nos dois
    bracos deixa metade do tratamento sem variar e subestima o efeito.
    """
    if traduzir and idioma == "pt":
        return [DIF_PT[d] for d in DIFICULDADES], dict(DIF_DE_PT)
    return list(DIFICULDADES), {}


CABECALHO = {
    "pt": ("Você é um especialista em ensino de programação. Sua tarefa é classificar "
           "exercícios de programação segundo os tópicos que eles cobram."),
    "en": ("You are an expert in programming education. Your task is to classify "
           "programming exercises according to the topics they assess."),
}


INSTRUCAO_CATEGORIA = {
    ("pt", "livre"): ("Indique as categorias que o exercício cobra."),
    ("pt", "estrita"): ("Indique APENAS as categorias efetivamente necessárias para resolver "
                        "o exercício. Na dúvida, prefira menos categorias. A maioria dos "
                        "exercícios pertence a uma única categoria."),
    ("en", "livre"): ("Indicate the categories the exercise assesses."),
    ("en", "estrita"): ("Indicate ONLY the categories genuinely required to solve the "
                        "exercise. When in doubt, prefer fewer. Most exercises belong to "
                        "a single category."),
}


ROTULOS = {
    "pt": {"corpo": "Exercício", "resposta": "Responda em JSON.",
           "cats": "Categorias permitidas", "subs": "Assuntos permitidos",
           "difs": "Níveis permitidos"},
    "en": {"corpo": "Exercise", "resposta": "Answer in JSON.",
           "cats": "Allowed categories", "subs": "Allowed topics",
           "difs": "Allowed levels"},
}


INSTRUCAO_DIFICULDADE = {
    "pt": ("Estime o nível de dificuldade do exercício para um estudante de disciplina "
           "introdutória de programação, em uma escala de 5 níveis."),
    "en": ("Estimate the difficulty level of the exercise for a student in an "
           "introductory programming course, on a 5-level scale."),
}


# ATENCAO A REPRODUCAO: os dois bracos de diagnostico de 2026-09-06 rodaram com
# a redacao ANTERIOR desta instrucao, que nao dizia nada sobre quantidade. O
# resultado foi excesso de predicao (1,83 e 2,32 assuntos previstos contra 1,14
# do ouro; precisao 0,407 contra revocacao 0,654). A clausula de cardinalidade
# abaixo foi acrescentada depois, para que o braco de 2 estagios fique
# comparavel ao de estagio unico - que sempre a teve.
INSTRUCAO_ASSUNTO = {
    "pt": ("Dentro da categoria indicada, aponte o(s) assunto(s) específico(s) que o "
           "exercício cobra. Indique APENAS os realmente necessários para "
           "resolvê-lo. Na dúvida, prefira menos. A maioria dos exercícios cobra "
           "um único assunto."),
    "en": ("Within the given category, indicate the specific topic(s) the exercise "
           "assesses. Indicate ONLY those genuinely required to solve it. When in "
           "doubt, prefer fewer. Most exercises assess a single topic."),
}


# Estagio UNICO: o modelo ve os 102 assuntos de uma vez e nao recebe nenhuma
# pista de categoria. A categoria e DERIVADA do assunto escolhido - nenhum dos
# 102 assuntos pertence a mais de uma categoria, entao o assunto ja determina o
# par. E este o pipeline avaliavel: os bracos de dois estagios ou entregam a
# categoria de ouro ao modelo (vazamento) ou herdam o recorte do estagio 1.
# Enquadramento DIDATICO. A analise de erro de 2026-09-06 mostrou que os dois
# modos de falha do gpt-4.1-mini nao eram de conhecimento, e sim de leitura da
# taxonomia:
#   * ouro "Estruturas de Decisao" -> modelo "Matematica Basica" (46x): ele
#     classificava pelo TEMA do enunciado, e a taxonomia do Neps classifica
#     pela CONSTRUCAO DE PROGRAMACAO que o exercicio faz praticar.
#   * ouro "String: Simples" -> modelo "Strings" (49x): sao dois rotulos quase
#     homonimos em categorias diferentes, e a lista plana nao dizia qual e qual.
INSTRUCAO_ASSUNTO_DIDATICO = {
    "pt": ("Leia o exercício por inteiro e aponte o(s) assunto(s) que ele cobra." + "\n\n"
           "A taxonomia é DIDÁTICA: classifique pela construção de programação "
           "que o exercício faz o estudante praticar, NÃO pelo tema do enunciado. "
           "Um exercício que pede uma condição sobre números é 'Estruturas de "
           "Decisão', não 'Matemática Básica'; um que pede um laço para somar é "
           "'Estruturas de Repetição'. Só use assuntos de matemática, geometria "
           "ou algoritmos avançados quando a dificuldade real do exercício estiver "
           "ali, e não no conteúdo do enunciado." + "\n\n"
           "Os assuntos estão agrupados pela categoria a que pertencem: use o "
           "grupo para desambiguar nomes parecidos. Escolha APENAS entre os "
           "assuntos listados, e somente os realmente necessários. Na dúvida, "
           "prefira menos. A maioria dos exercícios cobra um único assunto."),
    "en": ("Read the whole exercise and indicate the topic(s) it assesses." + "\n\n"
           "The taxonomy is DIDACTIC: classify by the programming construct the "
           "exercise makes the student practice, NOT by the theme of the "
           "statement. Topics are grouped by their category: use the group to "
           "disambiguate similar names. Choose ONLY from the listed topics, and "
           "only those genuinely required. When in doubt, prefer fewer."),
}


# Enquadramento FOCO: a correcao do didatico. O didatico consertou o vies
# tematico (revocacao de "Estruturas de Decisao" 0,38 -> 0,97; falsos positivos
# de "Matematica Basica" 64 -> 11) mas empurrou forte demais: o modelo passou a
# marcar as construcoes basicas em TUDO (+138 FP em "Estruturas de Decisao",
# +87 em "Repeticao"), porque quase toda solucao usa um if e um laco. O ganho
# liquido em Jaccard foi so +0,010. Aqui a regra fica explicita: o rotulo e o
# FOCO do exercicio, nao todo recurso que a solucao usaria.
# Desambiguacao de pares quase-homonimos. Motivada por uma falha TOTAL: nas tres
# versoes do prompt, "String: Simples" teve revocacao 0,00 em 74 atribuicoes de
# ouro - o modelo respondia "Strings" 49 vezes. Sao rotulos de categorias
# diferentes e a lista agrupada sozinha nao resolveu.
#
# A regra veio de ler o ouro: "Strings" (Programacao Basica) e a LICAO sobre
# texto como tipo de dado, com enunciado de instrucao direta; "String: Simples"
# (Strings) e um PROBLEMA com narrativa cuja solucao processa texto. O sinal de
# superficie e fraco (16 % contra 1 % abrem com "Faca um programa"), entao aqui
# vai a regra E exemplos - e os exemplos saem so da parte de SELECAO, nunca do
# conjunto de teste, senao a medida ficaria contaminada.
DESAMBIGUACAO = {
    "pt": ("Pares que costumam ser confundidos:" + "\n"
           "- 'Strings' (categoria Programação Básica) é a LIÇÃO sobre manipular "
           "texto como tipo de dado. O enunciado é uma instrução direta, sem "
           "história. Exemplo: 'Faça um programa para ler uma string S e uma "
           "letra C, e imprima quantas vezes C aparece em S.' -> Strings" + "\n"
           "- 'String: Simples' (categoria Strings) é um PROBLEMA com contexto "
           "narrativo, em que o estudante primeiro modela a situação e depois "
           "processa texto. Exemplo: 'A maioria das universidades usa o "
           "vestibular para selecionar alunos. Dado o gabarito e as respostas "
           "de um candidato, calcule sua nota.' -> String: Simples" + "\n"
           "Na dúvida entre os dois: se o enunciado conta uma história antes de "
           "pedir o programa, é 'String: Simples'."),
    "en": ("Commonly confused pairs: 'Strings' (Programação Básica) is the "
           "lesson on text as a data type, stated as a direct instruction; "
           "'String: Simples' (Strings) is a narrative problem whose solution "
           "processes text."),
}


INSTRUCAO_ASSUNTO_FOCO = {
    "pt": ("Leia o exercício por inteiro e aponte o(s) assunto(s) que ele cobra." + "\n\n"
           "A taxonomia é DIDÁTICA: o rótulo é o que o exercício existe para "
           "ENSINAR, não o tema do enunciado nem todo recurso que a solução "
           "usaria. Classifique pelo FOCO: qual é a dificuldade central, aquilo "
           "que o estudante precisa aprender para resolvê-lo." + "\n\n"
           "Duas consequências disso:" + "\n"
           "- Um exercício cuja dificuldade está em decidir entre casos é "
           "'Estruturas de Decisão', não 'Matemática Básica' só porque o "
           "enunciado fala de números." + "\n"
           "- Mas quase toda solução usa condicionais, laços e leitura de "
           "entrada. NÃO marque 'Estruturas de Decisão', 'Estruturas de "
           "Repetição', 'Operações Básicas' ou 'Entrada e Saída' apenas porque "
           "aparecem na solução: marque só quando praticá-los É o objetivo do "
           "exercício. Num problema de grafos que usa um laço, o assunto é o de "
           "grafos." + "\n\n"
           "Os assuntos estão agrupados pela categoria a que pertencem: use o "
           "grupo para desambiguar nomes parecidos. Escolha APENAS entre os "
           "assuntos listados. A maioria dos exercícios tem UM único assunto; "
           "só indique mais de um se houver mesmo duas dificuldades centrais."),
    "en": ("Read the whole exercise and indicate the topic(s) it assesses." + "\n\n"
           "The taxonomy is DIDACTIC: the label is what the exercise exists to "
           "TEACH - its central difficulty - not the theme of the statement nor "
           "every construct the solution would use. Almost every solution uses "
           "conditionals, loops and input reading: only mark those when "
           "practising them IS the point of the exercise. Topics are grouped by "
           "category: use the group to disambiguate similar names. Most "
           "exercises have a single topic."),
}


INSTRUCAO_ASSUNTO_UNICO = {
    "pt": ("Leia o exercício por inteiro e aponte o(s) assunto(s) que ele efetivamente "
           "cobra. Escolha APENAS entre os assuntos listados, e somente os "
           "realmente necessários para resolvê-lo. Na dúvida, prefira menos. A "
           "maioria dos exercícios cobra um único assunto."),
    "en": ("Read the whole exercise and indicate the topic(s) it actually assesses. "
           "Choose ONLY from the listed topics, and only those genuinely required "
           "to solve it. When in doubt, prefer fewer. Most exercises assess a "
           "single topic."),
}


def texto_exercicio(doc, max_chars=4000):
    partes = [f"Título: {doc.get('titulo','')}"]
    for rotulo, campo in (("Enunciado", "statement_md"), ("Entrada", "input_spec"),
                          ("Saída", "output_spec"), ("Restrições", "constraints")):
        v = (doc.get(campo) or "").strip()
        if v:
            partes.append(f"{rotulo}: {v}")
    t = "\n".join(partes)
    return t[:max_chars]


def ordena(rotulos, ordem, semente):
    r = list(rotulos)
    if ordem == "canonica":
        return r
    if ordem == "inversa":
        return r[::-1]
    rnd = random.Random(semente)
    rnd.shuffle(r)
    return r


def glossario(cats, subs, max_assuntos=6):
    """Descreve cada categoria pelos assuntos que ela contem.

    Motivo: no piloto o qwen2.5 NUNCA previu "Tecnicas de Programacao" (F1=0,00
    com suporte 11). O rotulo e opaco pelo nome: ele agrupa Estrategia Gulosa,
    Programacao Dinamica, Ordenacao e Busca Binaria, que um modelo tende a
    chamar de "Estruturas de Dados". Dar os assuntos como glosa testa se a falha
    e de CONHECIMENTO do modelo ou apenas de nomenclatura da taxonomia.
    """
    linhas = []
    for c in cats:
        exemplos = (subs.get(c) or [])[:max_assuntos]
        if exemplos:
            linhas.append(f"- {c}: inclui {', '.join(exemplos)}")
        else:
            linhas.append(f"- {c}")
    return "\n".join(linhas)


def lista_agrupada(opcoes, subs):
    """Os assuntos sob cabecalhos de categoria, para o TEXTO do prompt.

    A ordem dos cabecalhos e dos assuntos neste texto permanece canonica.
    --ordem afeta o enum do esquema, nao esta lista agrupada. A comparacao
    arquivada de assuntos, portanto, nao inverteu a ordem textual do prompt.

    O enum do esquema continua plano - ele tem de casar exatamente com os
    rotulos do ouro. O agrupamento existe so para desambiguar homonimos: numa
    lista plana o modelo trocava "String: Simples" por "Strings" 49 vezes,
    porque nada dizia que um e algoritmo de string e o outro e a licao basica
    de manipulacao de texto.
    """
    perm = set(opcoes)
    linhas = []
    for cat in sorted(subs):
        itens = [a for a in subs[cat] if a in perm]
        if itens:
            linhas.append(f"[{cat}] " + " | ".join(itens))
    return chr(10).join(linhas)


def monta_prompt(doc, tarefa, opcoes, idioma, cardinalidade, ordem, semente,
                 categoria_dada=None, glosa=None, subs_agrupado=None,
                 enquadramento="foco", desambiguar=False):
    L = ROTULOS[idioma]
    ops = ordena(opcoes, ordem, semente)
    linhas = [CABECALHO[idioma], ""]
    if tarefa == "categoria":
        linhas.append(INSTRUCAO_CATEGORIA[(idioma, cardinalidade)])
        chave = L["cats"]
    elif tarefa == "assunto":
        # sem categoria dada = estagio unico; a instrucao muda porque "dentro
        # da categoria indicada" nao faria sentido sem categoria nenhuma
        if categoria_dada:
            linhas.append(INSTRUCAO_ASSUNTO[idioma])
        elif subs_agrupado:
            linhas.append(INSTRUCAO_ASSUNTO_FOCO[idioma]
                          if enquadramento == "foco"
                          else INSTRUCAO_ASSUNTO_DIDATICO[idioma])
        else:
            linhas.append(INSTRUCAO_ASSUNTO_UNICO[idioma])
        if categoria_dada:
            linhas.append(f"Categoria: {categoria_dada}")
        chave = L["subs"]
    else:
        linhas.append(INSTRUCAO_DIFICULDADE[idioma])
        chave = L["difs"]
    if subs_agrupado:
        linhas += ["", f"{chave} (agrupados por categoria):",
                   lista_agrupada(ops, subs_agrupado)]
        if desambiguar:
            linhas += ["", DESAMBIGUACAO[idioma]]
    else:
        linhas += ["", f"{chave}: {json.dumps(ops, ensure_ascii=False)}"]
    if glosa:
        rotulo_glosa = ("O que cada categoria abrange" if idioma == "pt"
                        else "What each category covers")
        linhas += ["", f"{rotulo_glosa}:", glosa]
    linhas += ["", f"{L['corpo']}:", texto_exercicio(doc), "", L["resposta"]]
    return "\n".join(linhas), ops


def esquema_para(tarefa, opcoes):
    if tarefa == "dificuldade":
        return {"type": "object",
                "properties": {"dificuldade": {"type": "string", "enum": opcoes}},
                "required": ["dificuldade"]}
    chave = "categorias" if tarefa == "categoria" else "assuntos"
    return {"type": "object",
            "properties": {chave: {"type": "array", "minItems": 1,
                                   "items": {"type": "string", "enum": opcoes}}},
            "required": [chave]}


def extrai(obj, tarefa):
    if not isinstance(obj, dict):
        return None
    if tarefa == "dificuldade":
        v = obj.get("dificuldade")
        return [v] if isinstance(v, str) else None
    v = obj.get("categorias" if tarefa == "categoria" else "assuntos")
    if isinstance(v, list):
        return [x for x in v if isinstance(x, str)]
    return [v] if isinstance(v, str) else None


def assuntos_de(categorias, subs):
    """Uniao ORDENADA e sem repeticao dos assuntos das categorias dadas.

    Unir importa: nos 83 exercicios cujos assuntos atravessam mais de uma
    categoria, recortar o enum a UMA categoria deixava 100 das 1 990
    atribuicoes (5,0 %) INALCANCAVEIS - o rotulo certo nem estava na lista, e o
    erro contava contra o modelo sendo da montagem do prompt.
    """
    vistos, opcoes = set(), []
    for c in categorias:
        for a in (subs.get(c) or []):
            if a not in vistos:
                vistos.add(a)
                opcoes.append(a)
    return opcoes


def categorias_ouro(doc, subs):
    gt = (doc.get("labels") or {}).get("ground_truth") or {}
    return [c for c in (gt.get("categorias") or []) if c in subs]


def opcoes_assunto(doc, subs, previstas=None):
    """Enum do estagio 2 para um exercicio, sempre so com rotulos do Neps.

    condicionamento UNICO (previstas="unico"): os 102 assuntos de uma vez, sem
    pista de categoria. E o pipeline avaliavel - a categoria sai DERIVADA do
    assunto escolhido, porque nenhum assunto pertence a duas categorias.

    condicionamento OURO (previstas=None): usa as categorias de referencia.
    E o TETO do estagio 2 isolado - mede o acerto de assunto sem o erro do
    estagio 1 no caminho.

    condicionamento PREVISTO (previstas={id: [categorias]}): usa o que o
    estagio 1 realmente respondeu. E o pipeline REALISTA: se o estagio 1 errou
    a categoria, os assuntos de ouro ficam fora do enum de proposito - essa
    propagacao de erro e exatamente o que este braco existe para medir, entao
    aqui NAO se completa com o ouro.
    """
    if previstas == "unico":
        # todos os 102, em ordem estavel, e NENHUMA categoria no prompt
        return assuntos_de(sorted(subs), subs), None
    if previstas is None:
        cats = categorias_ouro(doc, subs)
    else:
        cats = [c for c in (previstas.get(doc["_id"]) or []) if c in subs]
    if not cats:
        return None, None
    return assuntos_de(cats, subs), ", ".join(cats)


# Perfis MEDIDOS com uma chamada real de validacao (2026-08-21), nao estimados.
# Dois detalhes so aparecem quando se roda de verdade:
#   * a familia gpt-5 RECUSA temperature=0 ("Only the default (1) is supported"),
#     entao nao existe braco deterministico com ela;
#   * ela gasta TOKENS DE RACIOCINIO que contam no max_completion_tokens. Com
#     200, o gpt-5-mini consumiu os 200 em raciocinio e devolveu conteudo VAZIO
#     (finish_reason=length). O lote inteiro teria voltado vazio - e cobrado.
PERFIS = {
    # modelo:        (aceita_temp, saida_tipica, US$/M entrada, US$/M saida)  padrao (nao-batch)
    "gpt-4o-mini":   (True,   10, 0.15, 0.60),
    "gpt-4.1-mini":  (True,   10, 0.40, 1.60),
    "gpt-4.1-nano":  (True,   10, 0.10, 0.40),
    "gpt-5":         (False, 386, 1.25, 10.00),  # medido: raciocina muito
    "gpt-5.1":       (False,  28, 1.25, 10.00),  # medido: raciocinio ADAPTATIVO, quase zero
    "gpt-5-mini":    (False, 287, 0.25, 2.00),   # medido no lote real
    "gpt-5-nano":    (False, 1123, 0.05, 0.40),  # medido no lote real
}


# Teto de tokens por modelo que raciocina. MEDIDO no lote real de 1 734 pedidos:
#   gpt-5-mini: media 287 de saida, 5 estouros em 1 734 (0,3 %) com teto 2 000
#   gpt-5-nano: media 949 nos sucessos, e 265 de 1 733 (15,3 %) bateram os 2 000
#               e voltaram VAZIOS. Precisa de bem mais folga.
TETO_RACIOCINIO = {"gpt-5-nano": 5000, "gpt-5-mini": 3000,
                   "gpt-5": 4000, "gpt-5.1": 2000}


TETO_PADRAO_RACIOCINIO = 3000


def perfil(modelo):
    for k, v in PERFIS.items():
        if modelo.startswith(k):
            return v
    return (True, 40, None, None)   # desconhecido: assume que aceita temperatura
