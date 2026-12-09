"""Code copied without changes from the Pratique OBI collector.

Source file: coletores_v2/obi.py
SHA-256 of the source file: 1f136e7ba668806bc7fdeecca336bd789ddfb36ee690f895ad1893bf4fd70b14

This is the code that produced the texts and prompts used in the article. The
definitions below were extracted automatically from the source file, keeping
their original order, wording and comments, which are in Portuguese. Only the
parts needed to turn a downloaded page or API response into a record, or a
record into a prompt, were kept. HTTP clients, browser automation and crawling
loops were left out.
"""
import hashlib
import logging
import re
from datetime import datetime, timezone
from urllib.parse import urljoin

from bs4 import BeautifulSoup


VERSAO_COLETOR = "obi/2.0.0"


BASE = "https://olimpiada.ic.unicamp.br"


# Rotulos exatamente como o site os apresenta em /pratique/.
MODALIDADES = {
    "ij": {"nome": "Nível Júnior", "programa": "Iniciação", "nivel": 1},
    "i1": {"nome": "Nível 1", "programa": "Iniciação", "nivel": 2},
    "i2": {"nome": "Nível 2", "programa": "Iniciação", "nivel": 3},
    "pj": {"nome": "Nível Júnior", "programa": "Programação", "nivel": 4},
    "p1": {"nome": "Nível 1", "programa": "Programação", "nivel": 5},
    "p2": {"nome": "Nível 2", "programa": "Programação", "nivel": 6},
    "pu": {"nome": "Nível Sênior (antigo Universitário)", "programa": "Programação",
           "nivel": 7},
    # O indice /pratique/pu/ aponta para URLs com prefixo 'ps' em quase todos os
    # anos (2014-2018, 2020-2021); so 2019 usa 'pu'. Sao a MESMA trilha.
    "ps": {"nome": "Nível Sênior (antigo Universitário)", "programa": "Programação",
           "nivel": 7},
}


FASES = {"f1": 1, "f2": 2, "f3": 3}


SECOES = {
    "input_spec": ("entrada",),
    "output_spec": ("saida",),
    "constraints": ("restricoes",),
}


log = logging.getLogger("obi")


def agora_iso():
    return datetime.now(timezone.utc).isoformat()


def sem_acento(texto):
    import unicodedata
    t = unicodedata.normalize("NFKD", texto or "")
    return "".join(c for c in t if not unicodedata.combining(c))


def extrai_exemplos(corpo):
    """Le os casos de teste dos blocos <pre>, preservando as quebras de linha.

    A pagina alterna 'Entrada' e 'Saida' dentro de tabelas de exemplo; cada
    celula traz um <pre>. Emparelhamos na ordem em que aparecem.
    """
    blocos = [p.get_text() for p in corpo.find_all("pre")]
    casos = []
    for i in range(0, len(blocos) - 1, 2):
        entrada = blocos[i].replace("\r\n", "\n").strip("\n").rstrip("\t ")
        saida = blocos[i + 1].replace("\r\n", "\n").strip("\n").rstrip("\t ")
        casos.append({"input": entrada, "output": saida})
    if len(blocos) % 2:
        log.debug("  numero impar de blocos <pre> (%d) - ultimo ignorado", len(blocos))
    return casos


def divide_secoes(corpo, titulo):
    """Separa o corpo do problema pelos cabecalhos reais da pagina.

    Percorre os nos em ORDEM DE DOCUMENTO em vez de andar pelos irmaos: na
    OBI os <h3> nao sao irmaos dos paragrafos que eles encabecam, entao um
    passeio por next_siblings nunca encontra o cabecalho seguinte e cada secao
    acaba engolindo todas as posteriores.
    """
    from bs4 import NavigableString, Tag

    for indesejado in corpo.find_all(["form", "script", "style"]):
        indesejado.decompose()
    for tabela in corpo.find_all("table"):
        if tabela.find("pre"):
            tabela.decompose()  # tabelas de exemplo ja viraram casos de teste
    for pre in corpo.find_all("pre"):
        pre.decompose()

    CABECALHOS = ("h1", "h2", "h3", "h4", "h5", "h6")
    resultado = {
        "statement_md": None, "input_spec": None, "output_spec": None,
        "constraints": None, "secoes_extras": {},
    }
    baldes = {"__enunciado__": []}
    atual = "__enunciado__"
    ignorar = False

    for no in corpo.descendants:
        if isinstance(no, Tag) and no.name in CABECALHOS:
            nome = no.get_text(strip=True)
            chave = sem_acento(nome).strip().lower()
            if no.name == "h1":
                atual, ignorar = "__enunciado__", False
                continue
            destino = None
            for campo, aliases in SECOES.items():
                if any(chave == a or chave.startswith(a) for a in aliases):
                    destino = campo
                    break
            if destino:
                atual, ignorar = destino, False
            elif chave.startswith("exemplo"):
                # ja capturado como casos de teste
                atual, ignorar = "__ignorado__", True
            else:
                atual, ignorar = f"extra::{nome}", False
            baldes.setdefault(atual, [])
            continue

        if ignorar or not isinstance(no, NavigableString):
            continue
        # evita contar o mesmo texto duas vezes (o pai ja o traria)
        if no.parent is not None and no.parent.name in CABECALHOS:
            continue
        texto = str(no)
        if texto.strip():
            baldes[atual].append(texto)

    def junta(partes):
        t = re.sub(r"[ \t]+", " ", "\n".join(partes))
        t = re.sub(r"\n{3,}", "\n\n", t)
        return t.strip() or None

    resultado["statement_md"] = junta(baldes.get("__enunciado__", []))
    for campo in ("input_spec", "output_spec", "constraints"):
        if campo in baldes:
            resultado[campo] = junta(baldes[campo])
    for chave, partes in baldes.items():
        if chave.startswith("extra::"):
            conteudo = junta(partes)
            if conteudo:
                resultado["secoes_extras"][chave[len("extra::"):]] = conteudo
    return resultado


def limpa_titulo_repetido(enunciado, titulo):
    """Remove o titulo repetido no inicio do enunciado (defeito A7: 97,7% na OBI)."""
    if not enunciado or not titulo:
        return enunciado
    alvo = sem_acento(titulo).strip().lower()
    if sem_acento(enunciado).strip().lower().startswith(alvo):
        return enunciado[len(titulo):].lstrip(" \t\n:-")
    return enunciado


def proxy_dificuldade(modalidade, fase):
    """Proxy ORDINAL de dificuldade: a OBI nao publica dificuldade nenhuma.

    Combina o nivel da trilha (Iniciacao Junior ate Programacao Senior) com a
    fase (fases posteriores sao eliminatorias e mais dificeis).
    """
    nivel = MODALIDADES.get(modalidade, {}).get("nivel")
    n_fase = FASES.get(fase)
    if nivel is None or n_fase is None:
        return None
    return {
        "nivel_trilha": nivel,
        "fase": n_fase,
        # escala combinada de 1 a 21, apenas ordinal - nao e uma medida calibrada
        "ordinal_combinado": (nivel - 1) * 3 + n_fase,
    }


def analisa_problema(html, meta, status):
    soup = BeautifulSoup(html, "html.parser")
    corpo = soup.select_one(
        "#main > section.inner-page > div > div > div.col-xl-8.col-md-12.align-items-stretch"
    ) or soup.select_one("#main")
    if corpo is None:
        raise ValueError("corpo do problema nao encontrado")

    h1 = corpo.find("h1")
    titulo = h1.get_text(strip=True) if h1 else (
        (soup.title.get_text() if soup.title else "").replace("Pratique - ", "").strip()
    )
    imagens = [urljoin(BASE, im["src"]) for im in corpo.find_all("img") if im.get("src")]
    casos = extrai_exemplos(corpo)
    texto_todo = corpo.get_text(" ")
    # A trilha de Iniciacao usa questoes de multipla escolha: nao ha secao de
    # entrada/saida nem caso de teste. Marcamos o tipo em vez de gravar um
    # registro vazio como se fosse um exercicio de programacao.
    eh_multipla_escolha = (
        not corpo.find_all("h3")
        and not corpo.find_all("pre")
        and "Questão" in texto_todo
    )
    secoes = divide_secoes(corpo, titulo)
    secoes["statement_md"] = limpa_titulo_repetido(secoes["statement_md"], titulo)

    ident = f"obi:{meta['modalidade']}-{meta['ano']}-{meta['fase']}-{meta['slug']}"
    return {
        "_id": ident,
        "plataforma": "obi",
        "tipo": "multipla_escolha" if eh_multipla_escolha else "programacao",
        "id_origem": f"{meta['modalidade']}/{meta['ano']}/{meta['fase']}/{meta['slug']}",
        "canonical_url": meta["url"],
        "titulo": titulo,

        "statement_md": secoes["statement_md"],
        "input_spec": secoes["input_spec"],
        "output_spec": secoes["output_spec"],
        "constraints": secoes["constraints"],
        "secoes_extras": secoes["secoes_extras"] or None,

        "samples": casos,
        "n_samples": len(casos),

        # A OBI nao publica limite de tempo, de memoria nem dificuldade.
        # null e honesto; " " (como no v1) nao e.
        "limits": {"time_s": None, "memory_mb": None},
        "difficulty": None,
        "difficulty_pt": None,
        "difficulty_ordinal": None,
        "difficulty_proxy": proxy_dificuldade(meta["modalidade"], meta["fase"]),
        "n_solved": None,
        "score": None,

        "obi": {
            "modalidade": meta["modalidade"],
            "programa": MODALIDADES.get(meta["modalidade"], {}).get("programa"),
            "nivel": MODALIDADES.get(meta["modalidade"], {}).get("nome"),
            "ano": meta["ano"],
            "fase": meta["fase"],
            "slug": meta["slug"],
        },
        "labels": {"ground_truth": {"categorias": [], "assuntos": [], "rotulado": False}},
        "image_urls": imagens,
        "provenance": {
            "collected_at": agora_iso(),
            "collector_version": VERSAO_COLETOR,
            "http_status": status,
            "content_sha256": hashlib.sha256(html.encode("utf-8")).hexdigest(),
        },
    }
