"""Build the requests sent to the models, as scripts/06 and scripts/16 built them.

The original scripts read the exercises from MongoDB and wrote one batch file per
configuration. This module does the same from the JSONL files, calling the
prompt functions copied without changes into prompts.py and prompts_origin.py,
so that a request built here can be compared byte for byte with the archived
one through its SHA-256.

A configuration is identified, as in the article's data, by the model, the task
and the prompt variant. The variant string encodes every option of
scripts/06_rotula_llm.py that changes the prompt (language, cardinality
instruction, order of the labels, conditioning, framing and disambiguation).
"""
import collections
import json

from . import prompts as P
from . import prompts_origin as PO

ENDPOINT = "/v1/chat/completions"

# Two settings of scripts/06 changed after some runs, and the comments copied
# into prompts.py record both changes. The archived requests show the values in
# use at the time, and the overrides below restore them for those runs only.
#
# 1. The two-stage diagnostic runs of September 6th, 2026 used an earlier
#    wording of INSTRUCAO_ASSUNTO, without the sentences about the number of
#    topics (see the comment above INSTRUCAO_ASSUNTO). All 3,468 archived
#    requests of these runs contain the sentence below in its place.
# 2. The gpt-5-nano general-topic run used a ceiling of 2,000 completion
#    tokens. It was raised to 5,000 afterwards because 265 of its answers hit
#    the ceiling and came back empty (see the comment above TETO_RACIOCINIO).
EARLIER_SUBJECT_INSTRUCTION = ("Dentro da categoria indicada, aponte o(s) "
                               "assunto(s) específico(s) que o exercício cobra.")
OVERRIDES = {
    ("gpt-4.1-mini", "assunto", "pt|canonica|ouro"):
        {"instrucao_assunto": EARLIER_SUBJECT_INSTRUCTION},
    ("gpt-4.1-mini", "assunto", "pt|canonica|previsto@gpt-4.1-mini"):
        {"instrucao_assunto": EARLIER_SUBJECT_INSTRUCTION},
    ("gpt-5-nano", "categoria", "pt|estrita|canonica"):
        {"max_completion_tokens": 2000},
}


def load_taxonomy(taxonomy):
    """Categories and subjects in the order scripts/06 read them from MongoDB.

    MongoDB sorted by "rotulo" with its default binary comparison of UTF-8
    strings, which gives the same order as Python's sorted() on str.
    """
    cats = sorted(t["rotulo"] for t in taxonomy if t["tipo"] == "categoria")
    subs = {}
    for t in sorted((t for t in taxonomy if t["tipo"] == "assunto"),
                    key=lambda t: t["rotulo"]):
        subs.setdefault(t["categoria"], []).append(t["rotulo"])
    return cats, subs


def predicted_categories(runs, model, variant, task="categoria"):
    """Stage-1 categories used by the "previsto" conditioning.

    Same rule as carrega_categorias_previstas in scripts/06: majority vote over
    repetitions, or the single prediction without duplicates.
    """
    execucoes = collections.defaultdict(list)
    for r in runs:
        if (r["model"] == model and r["task"] == task
                and r["prompt_variant"] == variant and r.get("parsed_ok")):
            execucoes[r["exercise_id"]].append((r.get("run", 1), r.get("prediction") or []))
    previstas = {}
    for eid, listas in execucoes.items():
        listas = sorted(listas, key=lambda t: t[0])
        if len(listas) > 1:
            # Set iteration order depends on Python's string hashing, so a vote
            # over several runs can list the categories in a different order.
            # No published configuration used this branch.
            cont = collections.Counter()
            for _, x in listas:
                cont.update(set(x))
            limite = len(listas) / 2
            pred = ([r for r, n in cont.items() if n > limite]
                    or ([cont.most_common(1)[0][0]] if cont else []))
        else:
            pred = list(dict.fromkeys(listas[0][1]))
        if pred:
            previstas[eid] = pred
    return previstas


def parse_variant(task, variant):
    """Options of scripts/06_rotula_llm.py encoded in a prompt variant."""
    parts = variant.split("|")
    opts = {"com_glossario": "glosa" in parts, "desambiguar": "desamb" in parts,
            "rotulos_traduzidos": "rotpt" in parts, "condicionamento": None,
            "fonte_categoria": None, "enquadramento": None}
    if task == "assunto":
        opts["idioma"], opts["ordem"], cond = parts[0], parts[1], parts[2]
        opts["cardinalidade"] = "estrita"   # not used by subject prompts
        if cond.startswith("previsto@"):
            opts["condicionamento"], opts["fonte_categoria"] = "previsto", cond.split("@", 1)[1]
        else:
            opts["condicionamento"] = cond
        opts["enquadramento"] = ("foco" if "foco" in parts else
                                 "didatico" if "didatico" in parts else "tema")
    else:
        opts["idioma"], opts["cardinalidade"], opts["ordem"] = parts[:3]
    if opts["ordem"] not in ("canonica", "inversa"):
        # scripts/06 seeded the shuffle with Python's hash() of the exercise
        # id, which changes between processes. No published run used it.
        raise ValueError(f"label order '{opts['ordem']}' cannot be rebuilt")
    return opts


def split_custom_id(custom_id):
    """'neps:1|assunto|pt|canonica|unico|r1' -> ('neps:1', 'assunto', 'pt|canonica|unico', 1)."""
    parts = custom_id.split("|")
    return parts[0], parts[1], "|".join(parts[2:-1]), int(parts[-1][1:])


class Builder:
    """Builds request lines from the exercises, the taxonomy and the stored runs."""

    def __init__(self, exercises, taxonomy, runs):
        self.E = {d["_id"]: d for d in exercises}
        self.cats, self.subs = load_taxonomy(taxonomy)
        self.runs = runs
        self._previstas = {}
        origin_docs = [d for d in exercises if d.get("plataforma") == "neps"
                       and (d.get("source_ref") or {}).get("titulo") is not None]
        self.competitions = PO.competicoes(origin_docs)

    def previstas(self, model, variant="pt|estrita|canonica"):
        key = (model, variant)
        if key not in self._previstas:
            self._previstas[key] = predicted_categories(self.runs, model, variant)
        return self._previstas[key]

    def prompt(self, doc, task, variant, model=None):
        """Prompt text and label options, or (None, None) when 06 skipped the exercise."""
        o = parse_variant(task, variant)
        categoria_dada = None
        if task == "categoria":
            opcoes = self.cats
        elif task == "assunto":
            if o["condicionamento"] == "unico":
                previstas = "unico"
            elif o["condicionamento"] == "ouro":
                previstas = None
            else:
                previstas = self.previstas(o["fonte_categoria"])
            opcoes, categoria_dada = P.opcoes_assunto(doc, self.subs, previstas)
            if not opcoes:
                return None, None
        else:
            opcoes, _ = P.rotulos_dificuldade(o["idioma"], o["rotulos_traduzidos"])
        agrupado = (self.subs if (task == "assunto" and o["condicionamento"] == "unico"
                                  and o["enquadramento"] in ("foco", "didatico")) else None)
        glosa = (P.glossario(self.cats, self.subs)
                 if (o["com_glossario"] and task == "categoria") else None)
        texto, ops = P.monta_prompt(
            doc, task, opcoes, o["idioma"], o["cardinalidade"], o["ordem"],
            semente=None, categoria_dada=categoria_dada, glosa=glosa,
            subs_agrupado=agrupado, enquadramento=o["enquadramento"] or "foco",
            desambiguar=o["desambiguar"])
        earlier = OVERRIDES.get((model, task, variant), {}).get("instrucao_assunto")
        if earlier:
            atual = P.INSTRUCAO_ASSUNTO[o["idioma"]]
            assert texto.count(atual) == 1
            texto = texto.replace(atual, earlier)
        return texto, ops

    def request(self, model, custom_id, temperature=0.0):
        """The request object of one archived batch line, or None."""
        eid, task, variant, run = split_custom_id(custom_id)
        doc = self.E[eid]
        if task == "origem":
            return self.origin_request(doc, model)
        texto, ops = self.prompt(doc, task, variant, model)
        if texto is None:
            return None
        esquema = P.esquema_para(task, ops)
        aceita_temp, _, _, _ = P.perfil(model)
        teto = OVERRIDES.get((model, task, variant), {}).get("max_completion_tokens")
        corpo = {
            "model": model,
            "messages": [{"role": "user", "content": texto}],
            "max_completion_tokens": teto or (
                300 if aceita_temp
                else P.TETO_RACIOCINIO.get(model, P.TETO_PADRAO_RACIOCINIO)),
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": f"rotulo_{task}",
                    "strict": True,
                    "schema": {**esquema, "additionalProperties": False},
                },
            },
        }
        if aceita_temp:
            corpo["temperature"] = temperature
        return {"custom_id": f"{eid}|{task}|{variant}|r{run}",
                "method": "POST", "url": ENDPOINT, "body": corpo}

    def origin_request(self, doc, model):
        """Request of the contamination probe, as scripts/16 --gerar wrote it."""
        comps = self.competitions
        esquema = {
            "type": "object",
            "properties": {"competicao": {"type": "string",
                                          "enum": comps + ["DESCONHECIDO"]}},
            "required": ["competicao"], "additionalProperties": False,
        }
        return {
            "custom_id": f"{doc['_id']}|origem|{PO.VARIANTE}|r1",
            "method": "POST", "url": ENDPOINT,
            "body": {
                "model": model,
                "messages": [{"role": "user", "content": PO.prompt(doc, comps)}],
                "max_completion_tokens": 3000,
                "response_format": {"type": "json_schema", "json_schema": {
                    "name": "origem", "strict": True, "schema": esquema}},
            },
        }

    def ollama_request(self, model, custom_id, temperature=0.0):
        """Body sent to Ollama's /api/generate by scripts/06 (chama_ollama)."""
        eid, task, variant, _ = split_custom_id(custom_id)
        texto, ops = self.prompt(self.E[eid], task, variant, model)
        if texto is None:
            return None
        return {"model": model, "prompt": texto, "stream": False,
                "format": P.esquema_para(task, ops),
                "options": {"temperature": temperature, "num_predict": 200}}


def line_of(request):
    """The exact line scripts/06 and scripts/16 wrote for a request."""
    return json.dumps(request, ensure_ascii=False)

