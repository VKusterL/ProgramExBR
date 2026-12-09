"""Code copied without changes from the SPOJ Brasil collector.

Source file: coletores_v2/spojbr.py
SHA-256 of the source file: 0eb0d875389cb62f1c4f22a42d21323309bca300d315f07fdd40d778b72b6f64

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


VERSAO_COLETOR = "spojbr/2.0.0"


BASE = "https://br.spoj.com"


SECOES = {
    "input_spec": ("entrada", "input"),
    "output_spec": ("saida", "output"),
    "constraints": ("restricoes", "restrictions", "constraints", "limites"),
}


IGNORAR_SECAO = ("exemplo", "example", "sample", "exemplos")


RE_DESAFIO = re.compile(r"Just a moment|cf-browser-verification|challenges\.cloudflare\.com",
                        re.I)


log = logging.getLogger("spoj")


def agora_iso():
    return datetime.now(timezone.utc).isoformat()


def sem_acento(t):
    import unicodedata
    t = unicodedata.normalize("NFKD", t or "")
    return "".join(c for c in t if not unicodedata.combining(c))


def le_probleminfo(soup):
    """Le a tabela .probleminfo por ROTULO, nao por posicao de linha.

    O v1 usava tr:nth-child(3) para o tempo e tr:nth-child(5) para a memoria -
    posicoes fixas que quebram se a tabela mudar.
    """
    info = {}
    tabela = soup.select_one("table.probleminfo")
    if not tabela:
        return info
    for linha in tabela.find_all("tr"):
        celulas = linha.find_all(["td", "th"])
        if len(celulas) < 2:
            continue
        chave = sem_acento(celulas[0].get_text(strip=True)).lower().rstrip(":")
        valor = celulas[1].get_text(" ", strip=True)
        if chave:
            info[chave] = valor
    return info


def numero(texto, sufixos=()):
    if not texto:
        return None
    t = sem_acento(texto).lower()
    for s in sufixos:
        t = t.replace(s, " ")
    m = re.search(r"\d+(?:[.,]\d+)?", t)
    return float(m.group(0).replace(",", ".")) if m else None


RE_ROT_IN = re.compile(r"^(entrada|input)s?\s*\d*\s*:?$", re.I)


RE_ROT_OUT = re.compile(r"^(saida|output)s?\s*\d*\s*:?$", re.I)


def extrai_exemplos(corpo):
    """Le os casos de teste dos blocos <pre>.

    O br.spoj.com poe ENTRADA E SAIDA NO MESMO <pre>, rotuladas por
    <strong>Entrada:</strong> / <strong>Saida:</strong>, e usa <br/> como quebra
    de linha:

        <pre><strong>Entrada:</strong><br/>4<br/>cardonha 9<br/>...
             <strong>Saida:</strong><br/>Instancia 1<br/>...</pre>

    Duas armadilhas, que juntas produziam 71% dos problemas sem caso algum:
      1. get_text() NAO converte <br/>, entao tudo virava uma linha so;
      2. o coletor pareava <pre>[0] com <pre>[1] supondo blocos separados - o
         que so acertava por acidente em paginas com figuras em ASCII.
    """
    from bs4 import NavigableString, Tag

    casos = []
    for pre in corpo.find_all("pre"):
        # <br/> e a quebra de linha real desta pagina.
        for br in pre.find_all("br"):
            br.replace_with("\n")

        atual = None
        buf = {"input": [], "output": []}
        achou_rotulo = False

        def fecha():
            ent = "\n".join("".join(buf["input"]).split("\n")).strip("\n")
            sai = "\n".join("".join(buf["output"]).split("\n")).strip("\n")
            if ent.strip() or sai.strip():
                casos.append({"input": ent.rstrip(), "output": sai.rstrip()})
            buf["input"], buf["output"] = [], []

        for no in pre.descendants:
            if isinstance(no, Tag) and no.name in ("strong", "b", "i", "em"):
                rot = sem_acento(no.get_text(" ", strip=True)).strip()
                if RE_ROT_IN.match(rot):
                    achou_rotulo = True
                    if buf["output"]:     # ja havia um par completo
                        fecha()
                    atual = "input"
                    continue
                if RE_ROT_OUT.match(rot):
                    achou_rotulo = True
                    atual = "output"
                    continue
            if isinstance(no, NavigableString):
                pai = no.parent.name if no.parent is not None else ""
                if pai in ("strong", "b", "i", "em"):
                    continue          # o texto do rotulo nao entra no caso
                if atual:
                    buf[atual].append(str(no))
        if achou_rotulo:
            fecha()

    if casos:
        return casos

    # Plano B: paginas sem rotulo dentro do <pre>. Ai sim os blocos alternam
    # entrada/saida, que era a suposicao original.
    blocos = []
    for pre in corpo.find_all("pre"):
        for br in pre.find_all("br"):
            br.replace_with("\n")
        t = pre.get_text().replace("\r\n", "\n").strip("\n")
        if t.strip():
            blocos.append(t)
    for i in range(0, len(blocos) - 1, 2):
        casos.append({"input": blocos[i].rstrip(), "output": blocos[i + 1].rstrip()})
    return casos


def divide_secoes(corpo, titulo):
    """Separa as secoes percorrendo os nos em ORDEM DE DOCUMENTO."""
    from bs4 import NavigableString, Tag

    for lixo in corpo.find_all(["script", "style", "form"]):
        lixo.decompose()
    for pre in corpo.find_all("pre"):
        pre.decompose()

    CABECALHOS = ("h1", "h2", "h3", "h4", "h5", "h6")
    resultado = {"statement_md": None, "input_spec": None, "output_spec": None,
                 "constraints": None, "secoes_extras": {}}
    baldes = {"__enunciado__": []}
    atual, ignorar = "__enunciado__", False

    for no in corpo.descendants:
        eh_cab = isinstance(no, Tag) and (
            no.name in CABECALHOS
            or (no.name in ("b", "strong")
                and len(no.get_text(strip=True)) < 30
                and no.parent is not None
                and no.parent.name in ("p", "div", "body"))
        )
        if eh_cab:
            nome = no.get_text(strip=True)
            chave = sem_acento(nome).strip().lower().rstrip(":")
            if not chave:
                continue
            destino = None
            for campo, aliases in SECOES.items():
                if any(chave == a or chave.startswith(a) for a in aliases):
                    destino = campo
                    break
            if destino:
                atual, ignorar = destino, False
                baldes.setdefault(atual, [])
            elif any(chave.startswith(x) for x in IGNORAR_SECAO):
                atual, ignorar = "__ignorado__", True
            elif no.name in CABECALHOS:
                atual, ignorar = f"extra::{nome}", False
                baldes.setdefault(atual, [])
            continue

        if ignorar or not isinstance(no, NavigableString):
            continue
        if no.parent is not None and no.parent.name in CABECALHOS + ("b", "strong"):
            continue
        if str(no).strip():
            baldes[atual].append(str(no))

    def junta(partes):
        # As partes vem de NavigableStrings soltas; elementos INLINE (b, tt, i,
        # code, sup, sub, a) partem o texto em varios pedacos. Juntar com "\n"
        # produzia lixo do tipo "um inteiro | n | ( | 1 <= n <= 100 | )".
        # Por isso juntamos com espaco e so preservamos as quebras que ja
        # existiam no texto original.
        t = " ".join(x.strip("\n") for x in partes)
        t = re.sub(r"[ \t]+", " ", t)
        t = re.sub(r" *\n *", "\n", t)
        return re.sub(r"\n{3,}", "\n\n", t).strip() or None

    resultado["statement_md"] = junta(baldes.get("__enunciado__", []))
    for campo in ("input_spec", "output_spec", "constraints"):
        if campo in baldes:
            resultado[campo] = junta(baldes[campo])
    for chave, partes in baldes.items():
        if chave.startswith("extra::"):
            v = junta(partes)
            if v:
                resultado["secoes_extras"][chave[len("extra::"):]] = v
    return resultado


def limpa_titulo_repetido(enunciado, titulo):
    if not enunciado or not titulo:
        return enunciado
    if sem_acento(enunciado).strip().lower().startswith(sem_acento(titulo).strip().lower()):
        return enunciado[len(titulo):].lstrip(" \t\n:-")
    return enunciado


def analisa_problema(html, meta):
    soup = BeautifulSoup(html, "html.parser")
    corpo = (soup.select_one("#problem-body")
             or soup.select_one("div.prob")
             or soup.select_one("#content"))
    if corpo is None:
        raise ValueError("corpo do problema nao encontrado")

    # O titulo confiavel vem do INDICE, nao da pagina do problema: o br.spoj.com
    # nao tem #problem-name, e o primeiro h1/h2 e o cabecalho do site.
    titulo = (meta.get("titulo_lista") or "").strip()
    if not titulo or titulo.lower() in ("spoj brasil", "spoj"):
        for sel in ("#problem-name", "h2.problem-name", "#content h2", "#content h3"):
            no = soup.select_one(sel)
            cand = no.get_text(strip=True) if no else ""
            if cand and cand.lower() not in ("spoj brasil", "spoj", "problems"):
                titulo = cand
                break
    if not titulo:
        bruto = soup.title.get_text(strip=True) if soup.title else ""
        titulo = re.sub(r"^SPOJ[^-]*-\s*(Problem\s*)?", "", bruto).strip()
    titulo = re.sub(r"^\s*" + re.escape(meta["codigo"]) + r"\s*-\s*", "", titulo).strip()
    titulo = titulo or meta["codigo"]

    info = le_probleminfo(soup)
    casos = extrai_exemplos(corpo)
    secoes = divide_secoes(corpo, titulo)
    secoes["statement_md"] = limpa_titulo_repetido(secoes["statement_md"], titulo)

    def acha(*chaves):
        for alvo in chaves:
            for k, v in info.items():
                if alvo in k:
                    return v
        return None

    tempo = acha("tempo limite", "time limit")  # ex.: "0.203s"
    memoria = acha("memory limit", "limite de memoria", "memoria")
    fonte = acha("origem", "resource", "fonte")
    autor = acha("adicionado por", "added by")
    data_pub = acha("data", "date")
    cluster = acha("cluster")
    linguagens = acha("linguagem permitida", "languages")

    return {
        "_id": f"spoj:{meta['codigo']}",
        "plataforma": "spoj",
        "tipo": "programacao",
        "id_origem": meta["codigo"],
        "canonical_url": meta["url"],
        "titulo": titulo,

        "statement_md": secoes["statement_md"],
        "input_spec": secoes["input_spec"],
        "output_spec": secoes["output_spec"],
        "constraints": secoes["constraints"],
        "secoes_extras": secoes["secoes_extras"] or None,

        "samples": casos,
        "n_samples": len(casos),

        "limits": {
            "time_s": numero(tempo, ["s", "segundos", "seconds"]),
            "memory_mb": numero(memoria, ["mb", "kb"]),
        },
        "difficulty": None, "difficulty_pt": None, "difficulty_ordinal": None,
        "n_solved": meta.get("n_resolveram"),
        "score": None,

        "spoj": {
            "codigo": meta["codigo"],
            "id_spoj": meta.get("id_spoj"),
            "acc_pct": meta.get("acc_pct"),
            "lista": meta.get("lista"),
            "adicionado_por": autor,
            "fonte_original": fonte,
            "publicado_em": data_pub,
            "cluster": cluster,
            "linguagens": linguagens,
            "probleminfo": info or None,
        },
        "source_ref": {"id": None, "titulo": fonte} if fonte else None,
        "labels": {"ground_truth": {"categorias": [], "assuntos": [], "rotulado": False}},
        "image_urls": [urljoin(meta["url"], im["src"])
                       for im in corpo.find_all("img") if im.get("src")],
        "provenance": {
            "collected_at": agora_iso(),
            "collector_version": VERSAO_COLETOR,
            "http_status": 200,
            "content_sha256": hashlib.sha256(html.encode("utf-8")).hexdigest(),
        },
    }
