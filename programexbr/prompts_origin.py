"""Code copied without changes from the contamination probe script.

Source file: scripts/16_contaminacao.py
SHA-256 of the source file: 969ee074ce072d15a0ed1c8f1ee24e15471729d7e186d707273c8f3844714fc5

This is the code that produced the texts and prompts used in the article. The
definitions below were extracted automatically from the source file, keeping
their original order, wording and comments, which are in Portuguese. Only the
parts needed to turn a downloaded page or API response into a record, or a
record into a prompt, were kept. HTTP clients, browser automation and crawling
loops were left out.
"""
import json


VARIANTE = "sondagem-origem"


def competicoes(docs):
    return sorted({d["source_ref"]["titulo"] for d in docs})


def prompt(doc, comps):
    corpo = " ".join(filter(None, [doc.get("statement_md"),
                                   doc.get("input_spec")]))[:2500]
    return (
        "Você conhece bancos de problemas de programação competitiva.\n\n"
        "Identifique de QUAL COMPETIÇÃO este exercício foi originalmente "
        "retirado. Se você não reconhece o exercício, responda exatamente "
        "\"DESCONHECIDO\" — não tente adivinhar.\n\n"
        f"Competições possíveis: {json.dumps(comps, ensure_ascii=False)}\n\n"
        f"Título: {doc.get('titulo')}\n"
        f"Enunciado: {corpo}\n\n"
        "Responda em JSON."
    )
