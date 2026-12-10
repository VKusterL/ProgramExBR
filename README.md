# ProgramExBR

ProgramExBR is a benchmark for classifying programming exercises in Brazilian
Portuguese by topic and difficulty level with large language models (LLMs). It
gathers 3,039 exercises from Neps Academy (2,030), Pratique OBI (494) and SPOJ
Brasil (515), the topics that Neps Academy assigns to 1,734 of them, the
difficulty levels it assigns to 1,809, and the 59,537 answers of the eight LLMs
evaluated in the article *Classifying Programming Exercises by Topic and
Difficulty Level in Brazilian Portuguese with Large Language Models: A
Benchmark*, by Vinicius Kuster Lodi, João Pedro M. Sena and Julio C. S. Reis.
The article has been submitted to the Revista Eletrônica de Iniciação Científica
em Computação (REIC).

The texts of the exercises are not in this repository, because they belong to
the platforms and to their authors, and none of the three platforms grants a
license to redistribute them. In their place, the repository publishes the
SHA-256 of every text field and a tool that collects the texts again from the
sources and checks them against these hashes. When every text matches, the tool
rebuilds the dataset file of the article byte for byte, and the analysis script
then recomputes the article's results from it. When a platform has edited an
exercise since the collection, the tool says which fields changed, and the
results that do not depend on the texts are still reproduced exactly.

## Contents

| Path | What it holds |
|---|---|
| `data/exercises_metadata.jsonl` | One record per exercise without its texts: identifiers, web addresses, reference labels, split into selection and test sets, groups of copies, authorship and provenance |
| `data/hydration_manifest.jsonl` | Where to collect each exercise, and the SHA-256 of each text field and of the whole record |
| `data/taxonomy.jsonl` | The 7 general topics, 102 specific topics and 5 difficulty levels of Neps Academy |
| `data/label_runs.jsonl.gz` | Every model answer, with its model, task, instruction and run |
| `data/archived_requests.json.gz` | The SHA-256 of every archived request that has an answer in the benchmark |
| `data/release_files.json` | The SHA-256 of the three dataset files that the analysis reads |
| `programexbr/` | The re-collection tool, the request rebuilder and the result comparison |
| `programexbr/parsers/`, `programexbr/prompts.py`, `programexbr/prompts_origin.py` | Code copied without changes from the collectors and from the labeling scripts |
| `scripts/` | The analysis that produces the article's numbers (`21_audita_release.py`) and its tests |
| `results/` | The analysis output reported in the article |
| `docs/DATA.md` | The fields of each file |

## Reproducing the article

The steps below were tested with Python 3.14.6 and need access to the
internet. The re-collection was also tested with Python 3.12.3.

```bash
git clone https://github.com/VKusterL/ProgramExBR.git
cd ProgramExBR
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

**1. Collect the texts.** The tool asks for a way to reach whoever runs it, an
e-mail address or a web page, and sends it in the User-Agent of every request,
so the platforms can contact that person.

```bash
python -m programexbr.hydrate --contact you@example.org
```

The tool keeps every download under `work/cache`, so an interrupted run resumes
where it stopped. At the end it writes `work/release/dados/exercises.jsonl`,
prints how many records are identical to the article's, and lists in
`work/hydration_report.json` each exercise that could not be verified and why.

**2. Rebuild the requests sent to the models.** The analysis reads two of these
files, so this step comes before the next one.

```bash
python -m programexbr.rebuild_requests
```

**3. Run the analysis** and compare its output with the one in `results/`.

```bash
python scripts/21_audita_release.py --root work
python -m programexbr.compare work/out/revisao/auditoria.json results/auditoria.json
```

The comparison goes value by value. Two runs of the analysis on the same data
write the same values with some keys in a different order, because that order
depends on Python's hash randomization and on the order in which the file
system lists the files.

## How the texts are restored

**Sources.** The tool reads each platform from the same source as the
original collection whenever it can, and tries the sources in this order.

| Platform | Sources |
|---|---|
| Neps Academy | The public API, `api.neps.academy/programming-exercise/{id}` |
| Pratique OBI | The exercise page at `olimpiada.ic.unicamp.br`, then the copies kept by the Internet Archive |
| SPOJ Brasil | Pages saved from a browser, if given, then the copies kept by the Internet Archive |

SPOJ Brasil asks browsers to pass a Cloudflare check, so the tool does not read
`br.spoj.com` by default. With `--spoj-pages DIR`, it reads pages saved by hand
from a browser and named after the problem code (for example `ACIDO.html`).
With `--spoj-live`, it also tries `br.spoj.com` itself, stops trying at the
first Cloudflare check and never tries to pass it. In the Internet Archive, the
tool reads first the copy named in the manifest (`archive_timestamp`), which for
513 exercises of SPOJ Brasil is the copy that matched the hashes on December
9th, 2026. It then reads the copy nearest to the collection date and, if no copy
has matched yet, up to six other copies from the index of the archive, nearest
to the collection date first. The index lists consecutive captures with the same
content only once.

**Parsing.** The tool turns each page or API response into a record with the
code that built the dataset. The modules in `programexbr/parsers/` were
extracted from the collectors without changes, and each one names its source
file and the SHA-256 of that file. The SPOJ Brasil collector read each page
through the Chromium browser, which builds the page from the server's bytes
with the parsing algorithm of the HTML Standard, and the collector's code then
read the page that the browser had built. The tool therefore builds each
archived copy with html5lib, which implements the same algorithm, before the
collector's code reads it. The algorithm turns CR LF line breaks into LF,
decodes character references written without their final semicolon, closes an
open paragraph when another paragraph or a heading starts, and opens again the
formatting elements that were open in the closed paragraph. With `html.parser`
alone, even after turning CR LF into LF, 7 of the 515 exercises differ in one
field each.

**Verification.** Seven fields of each record hold texts: `titulo`,
`statement_md`, `input_spec`, `output_spec`, `constraints`, `secoes_extras` and
`samples`. For each one, the manifest keeps the SHA-256 of
`json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))`
in UTF-8. In `samples`, the hash covers only the input and output of each case,
because Neps Academy changed the internal ids of the test cases after the
collection without changing their content, and the manifest keeps the original
ids so that the tool can put them back. A record counts as verified only when
all seven hashes match. Otherwise the tool keeps the source with the fewest
differing fields and reports which fields differ.

**Load on the platforms.** Requests go out one at a time, with a pause of 1.5
seconds per host (`--delay`) plus a random fraction of up to a quarter of it.
After an HTTP 429 or 5xx answer, the tool waits as long as the server asks in
`Retry-After`, or a growing time when it does not say, and tries again up to
five times. A second run makes no request for what is already in the cache,
unless `--refresh` asks it to retry what failed.

## What was checked

The figures below come from runs on December 9th, 2026.

- **Dataset.** The published metadata and hashes, joined to the original
  texts with the test-case ids of Neps Academy replaced by other numbers,
  rebuilt 3,039 of 3,039 records and an `exercises.jsonl` identical to the
  article's (SHA-256 `58176cdf…aecdee28`).
- **Requests.** From that dataset, `rebuild_requests` rebuilt 78,014 of 78,014
  archived request lines and 80 of 80 archived files byte for byte.
- **Analysis.** On those files, `21_audita_release.py` produced
  `rotulos_revisados.jsonl` byte-identical to the published one and an
  `auditoria.json` with every value equal to the published one.
- **Live sources.** The tool collected again a random sample of 100 exercises
  of Neps Academy and 50 of Pratique OBI, and all 515 of SPOJ Brasil, with 753
  requests: 100 to `api.neps.academy`, 50 to `olimpiada.ic.unicamp.br` and 603
  to `web.archive.org`. All 50 exercises of Pratique OBI matched their hashes on
  the live site, and 90 of the 100 of Neps Academy matched through the API,
  because the platform had edited the other 10 (see Limitations). For SPOJ
  Brasil, 513 of the 515 matched a copy in the Internet Archive. This count
  comes from reading again, with the current tool, the copies downloaded in
  that run. The run itself, made with version 1.0 of the tool, which read these
  copies without html5lib, matched 506, and every copy that matched then still
  matches.

## Running the models again

`rebuild_requests --config` writes the requests of one configuration of the
article, for the exercises that have an answer in it:

```bash
python -m programexbr.rebuild_requests --config gpt-5-mini categoria "pt|estrita|canonica" 1
python -m programexbr.rebuild_requests --config qwen2.5:7b categoria "pt|estrita|canonica" 1
```

For the models accessed through the OpenAI API, each line is a request in the
format of the OpenAI Batch API. For the two models run locally, each line holds
the body sent to the `/api/generate` endpoint of Ollama. The task names
(`categoria`, `assunto`, `dificuldade`) and the instructions
(`prompt_variant`) are those of `data/label_runs.jsonl.gz`. A new run may
produce different answers, since the providers may update the models accessed
through their APIs.

## Limitations

- **Requests without an archived copy.** Every answer obtained through the
  OpenAI API names the batch that produced it, but for 2,388 of the 55,020 the
  request file is not in the archive: the first run of `gpt-5-mini` on general
  topics (1,734 answers) and 654 answers of `gpt-4.1-mini` on specific topics,
  spread over three instructions. The tool generates these requests with the
  same code, but there is no copy to compare them with. The requests sent to
  Ollama were not archived either.
- **Changes on the platforms.** The texts were collected on August 21st and
  22nd, 2026, and an exercise edited on its platform after that no longer
  matches its hashes. In a random sample of 100 exercises of Neps Academy
  collected again on December 9th, 2026, 10 had been edited, with statements
  reworded or written anew and constraints corrected. For Neps Academy the tool
  has no second source, so these records keep the current texts. Only three
  sections of `auditoria.json` use the texts: `corpus`, `duplicates` and
  `lexical_baseline`. With the current versions of these 10 exercises, the
  analysis changed 4 values in `corpus`, 2 in `duplicates` and 687 in
  `lexical_baseline`, besides the SHA-256 of `exercises.jsonl`, and every other
  value stayed the same.
- **SPOJ Brasil.** These texts depend on the copies kept by the Internet
  Archive, or on pages saved from a browser. On December 9th, 2026, the archive
  kept no copy of `BOLICH09`, and no copy of `TABULE12` matched every field.
  The copy of `TABULE12` with the fewest differences, from August 2020, differs
  in four fields.

## Citation

Since the article has not been published yet, please cite this repository with
the metadata in [`CITATION.cff`](CITATION.cff), which GitHub also shows under
"Cite this repository". The earlier version of the dataset is described in:

> Lodi, V. K., Sena, J. P. M., and Reis, J. C. S. (2025). Building and Analyzing
> an Open Repository of Programming Exercises in Portuguese. In *Anais
> Estendidos do XXXI Simpósio Brasileiro de Sistemas Multimídia e Web
> (WebMedia)*, pages 45–48. SBC.
> [doi:10.5753/webmedia_estendido.2025.16359](https://doi.org/10.5753/webmedia_estendido.2025.16359)

## License

The code in `programexbr/` and `scripts/` is under the MIT license
([`LICENSE`](LICENSE)). The files in `data/` and `results/` are under the
Creative Commons Attribution-NonCommercial 4.0 International license
([`LICENSE-DATA`](LICENSE-DATA)), which covers what the authors produced and
not the exercises, which belong to the platforms and to their authors.
