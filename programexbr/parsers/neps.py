"""Code copied without changes from the Neps Academy collector.

Source file: coletores_v2/neps_api.py
SHA-256 of the source file: eb129058243529c99e8fc88f8e4e9022772a583a6c9c176c28e9d9a47d237750

This is the code that produced the texts and prompts used in the article. The
definitions below were extracted automatically from the source file, keeping
their original order, wording and comments, which are in Portuguese. Only the
parts needed to turn a downloaded page or API response into a record, or a
record into a prompt, were kept. HTTP clients, browser automation and crawling
loops were left out.
"""
import hashlib
import html
import json
import re
from datetime import datetime, timezone


VERSAO_COLETOR = "neps_api/2.0.0"


BASE_API = "https://api.neps.academy"


BASE_SITE = "https://neps.academy"


LOCALE = "br"


# A UI mostra "Muito Fácil"/"Muito Difícil" nos filtros e "Super Fácil"/"Super
# Difícil" nos cartoes, enquanto a API devolve estes valores. Ficamos com os da
# API e guardamos a escala ordinal explicitamente.
DIFICULDADES = ["very easy", "easy", "medium", "hard", "very hard"]


DIFICULDADE_ORDINAL = {d: i + 1 for i, d in enumerate(DIFICULDADES)}


DIFICULDADE_PT = {
    "very easy": "Muito Fácil",
    "easy": "Fácil",
    "medium": "Médio",
    "hard": "Difícil",
    "very hard": "Muito Difícil",
}


def normaliza_dificuldade(v):
    """Canoniza o separador da dificuldade devolvida pela API.

    A API do Neps NAO e consistente: alem de "very easy"/"very hard" ela
    devolve "very_easy" (22 casos), "very_hard" (12) e "very-easy" (2). Sem
    canonizar, esses registros ficam com difficulty_pt e difficulty_ordinal
    NULOS e, na rotulacao por LLM, o rotulo de ouro nem existe no enum
    oferecido ao modelo - eles contam como erro por construcao.
    """
    if not isinstance(v, str):
        return None
    v = " ".join(v.replace("_", " ").replace("-", " ").split()).lower()
    return v if v in DIFICULDADE_PT else None


# Cabecalhos de secao dentro do Markdown do enunciado.
SECOES = {
    "input_spec": ("entrada", "input"),
    "output_spec": ("saida", "output"),
    "constraints": ("restricoes", "restrictions", "constraints"),
}


def agora_iso():
    return datetime.now(timezone.utc).isoformat()


def sem_acento(texto):
    import unicodedata
    t = unicodedata.normalize("NFKD", texto or "")
    return "".join(c for c in t if not unicodedata.combining(c))


def sha256(obj):
    bruto = json.dumps(obj, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(bruto).hexdigest()


RE_CABECALHO = re.compile(r"^[ \t]*(#{1,6})[ \t]*(.+?)[ \t]*#*[ \t]*$", re.MULTILINE)


RE_BR = re.compile(r"\r?<br\s*/?>", re.IGNORECASE)


def normaliza_quebras(texto):
    """Converte o separador '\\r<br>' dos casos de teste em quebra de linha real.

    Este e o conserto do defeito A9: no dataset publicado NENHUM dos 4731 casos
    de teste preservava quebra de linha.
    """
    if not texto:
        return ""
    t = RE_BR.sub("\n", texto)
    t = html.unescape(t)
    t = t.replace("\r\n", "\n").replace("\r", "\n")
    return t.strip("\n")


def divide_secoes(markdown, titulo=None):
    """Separa o Markdown em enunciado / entrada / saida / restricoes.

    Diferente do coletor original, que adivinhava as secoes procurando a primeira
    palavra 'Entrada' solta no texto, aqui usamos os cabecalhos Markdown reais.
    Secoes desconhecidas sao PRESERVADAS em 'secoes_extras' - nada e descartado
    em silencio.
    """
    texto = (markdown or "").replace("\r\n", "\n").replace("\r", "\n")
    cabecalhos = list(RE_CABECALHO.finditer(texto))

    if not cabecalhos:
        return {
            "statement_md": limpa_titulo_repetido(texto.strip(), titulo),
            "input_spec": None, "output_spec": None, "constraints": None,
            "secoes_extras": {}, "tinha_cabecalhos": False,
        }

    blocos = []
    for i, m in enumerate(cabecalhos):
        fim = cabecalhos[i + 1].start() if i + 1 < len(cabecalhos) else len(texto)
        blocos.append((m.group(2).strip(), texto[m.end():fim].strip()))

    resultado = {
        "statement_md": limpa_titulo_repetido(texto[:cabecalhos[0].start()].strip(), titulo),
        "input_spec": None, "output_spec": None, "constraints": None,
        "secoes_extras": {}, "tinha_cabecalhos": True,
    }
    for nome, corpo in blocos:
        chave_norm = sem_acento(nome).strip().lower()
        destino = None
        for campo, aliases in SECOES.items():
            if any(chave_norm == a or chave_norm.startswith(a) for a in aliases):
                destino = campo
                break
        if destino and resultado[destino] is None:
            resultado[destino] = corpo
        elif destino:
            resultado[destino] += "\n\n" + corpo
        else:
            resultado["secoes_extras"].setdefault(nome, []).append(corpo)
    resultado["secoes_extras"] = {
        k: "\n\n".join(v) for k, v in resultado["secoes_extras"].items()
    }
    return resultado


def limpa_titulo_repetido(enunciado, titulo):
    """Remove o titulo repetido no inicio do enunciado (defeito A7).

    No dataset publicado isso afetava 99,4% dos registros do Neps.
    """
    if not enunciado or not titulo:
        return enunciado
    alvo = sem_acento(titulo).strip().lower()
    inicio = sem_acento(enunciado[:len(titulo) + 4]).strip().lower()
    if inicio.startswith(alvo):
        return enunciado[len(titulo):].lstrip(" \t\n:-")
    return enunciado


def normaliza_exercicio(bruto, rotulos, status_http, listagem=None):
    """Converte o JSON da API no registro canonico do ProgramExBR v2.

    'listagem' e o item correspondente de /programming-exercises. E preciso
    porque a DIFICULDADE so aparece na listagem, nunca no detalhe do exercicio.
    """
    listagem = listagem or {}
    ident = bruto.get("id")
    titulo = (bruto.get("title") or "").strip()
    secoes = divide_secoes(bruto.get("text"), titulo)

    casos = []
    for t in (bruto.get("tests") or []):
        casos.append({
            "id": t.get("id"),
            "input": normaliza_quebras(t.get("input")),
            "output": normaliza_quebras(t.get("output")),
        })

    fonte = bruto.get("source")
    # A dificuldade vem da listagem; o detalhe nao a devolve.
    dificuldade = normaliza_dificuldade(
        bruto.get("difficulty") or listagem.get("difficulty"))

    def pessoa(campo):
        v = bruto.get(campo)
        if isinstance(v, dict):
            return {"id": v.get("id"), "nome": v.get("name")}
        if isinstance(v, str) and v.strip():
            return {"id": None, "nome": v.strip()}
        return None

    return {
        "_id": f"neps:{ident}",
        "plataforma": "neps",
        "id_origem": ident,
        "canonical_url": f"{BASE_SITE}/{LOCALE}/exercise/{ident}",
        "titulo": titulo,

        "statement_md": secoes["statement_md"] or None,
        "input_spec": secoes["input_spec"],
        "output_spec": secoes["output_spec"],
        "constraints": secoes["constraints"],
        "secoes_extras": secoes["secoes_extras"] or None,

        "samples": casos,
        "n_samples": len(casos),

        "limits": {
            "time_s": bruto.get("time_limit"),
            "memory_mb": bruto.get("memory_limit"),
        },
        "difficulty": dificuldade,
        "difficulty_pt": DIFICULDADE_PT.get(dificuldade),
        "difficulty_ordinal": DIFICULDADE_ORDINAL.get(dificuldade),
        "n_solved": bruto.get("n_users", listagem.get("n_solved")),
        "score": bruto.get("score", listagem.get("score")),
        "is_free": bruto.get("is_free", listagem.get("is_free")),

        # Rotulos vindos da propria taxonomia do Neps: o ground truth.
        "labels": {
            "ground_truth": {
                "categorias": (rotulos or {}).get("categorias", []),
                "assuntos": (rotulos or {}).get("assuntos", []),
                "rotulado": bool(rotulos),
            }
        },

        # 'source' declara a origem do exercicio, ex. "OBI 2011 - Segunda Fase".
        # E a chave autoritativa para ligar Neps <-> OBI na deduplicacao.
        "source_ref": (
            {"id": fonte.get("id"), "titulo": fonte.get("title")}
            if isinstance(fonte, dict) else None
        ),
        "original_author": pessoa("original_author"),
        "added_by": pessoa("added_by"),
        "translated_by": pessoa("translated_by"),
        "image_url": bruto.get("image_url"),
        "tutorial_id": bruto.get("tutorial_id"),
        "created_at": bruto.get("created_at"),

        "provenance": {
            "collected_at": agora_iso(),
            "collector_version": VERSAO_COLETOR,
            "http_status": status_http,
            "api_endpoint": f"{BASE_API}/programming-exercise/{ident}",
            "content_sha256": sha256(bruto),
        },
    }
