# Data files

Field names are in Portuguese, as in the code that produced them. The values of
`plataforma` are `neps` (Neps Academy), `obi` (Pratique OBI) and `spoj` (SPOJ
Brasil). Exercise identifiers join the platform and the identifier at the source,
as in `neps:1`, `obi:p1-2006-f1-conversa` and `spoj:ACIDO`.

## `data/exercises_metadata.jsonl`

One JSON object per line, 3,039 lines, in the order of the article's dataset
file. Each object is the record of that file without its seven text fields
(`titulo`, `statement_md`, `input_spec`, `output_spec`, `constraints`,
`secoes_extras` and `samples`), with the other keys in their original order.

Fields present for every platform:

| Field | Content |
|---|---|
| `_id`, `plataforma`, `id_origem`, `canonical_url` | Identifier, platform, identifier at the source and web address of the exercise |
| `labels.ground_truth` | `categorias` (general topics) and `assuntos` (specific topics) assigned by Neps Academy, with `rotulado: true` for the 1,734 exercises that have them |
| `labels.predito` | Topics and difficulty level predicted for every exercise by `gpt-4.1-mini`, stored when the dataset was built (see below) |
| `split` | `selecao` (selection set, 1,083 exercises), `teste` (test set, 651) or `null` (no reference labels) |
| `difficulty`, `difficulty_pt`, `difficulty_ordinal` | Difficulty level assigned by Neps Academy, from `very easy` to `very hard`; `null` for Pratique OBI, SPOJ Brasil and 221 exercises of Neps Academy |
| `dedup` | Group of copies: `cluster_id`, `duplicate_of` (the copy kept as canonical), `eh_canonico`, `exclusivo` (every copy on the same platform), `plataformas`, `method` (`exato`, `source_ref+titulo`, `source_ref+texto` or `jaccard`), `score` and `tamanho_cluster` |
| `provenance` | `collected_at`, `collector_version`, `http_status`, `content_sha256` (SHA-256 of the API response or page as the collector read it) and, for Neps Academy, `api_endpoint` |
| `limits` | `time_s` and `memory_mb` |
| `n_samples` | Number of test cases shown in the statement |
| `n_solved`, `score` | As published by the platform; `null` where the collector did not record them (both for Pratique OBI, `score` for SPOJ Brasil) |
| `schema_version` | Version of the record layout (2) |

Fields of one platform only:

| Platform | Fields |
|---|---|
| Neps Academy | `added_by`, `created_at`, `original_author`, `translated_by`, `tutorial_id`, `image_url`, `is_free` (`false` for 278 exercises with restricted access) and `source_ref` (`id` and `titulo` of the source competition) |
| Pratique OBI | `obi` (`modalidade`, `programa`, `nivel`, `ano`, `fase`, `slug`), `tipo`, `image_urls` and `difficulty_proxy`, an ordinal built from the level of the track and the phase, since the OBI publishes no difficulty level |
| SPOJ Brasil | `spoj` (problem code, numeric id, acceptance rate, list, user who added the problem, original source, publication date, judge cluster, accepted languages and the information table of the page), `source_ref` (`titulo` of the source competition), `tipo` and `image_urls` |

`labels.predito` holds `assuntos`, the `categorias` derived from them (no
specific topic belongs to two general topics), `dificuldade`, `modelo`,
`variante` (the instruction), `rotulado_em`, and two agreement fields computed
when the dataset was built, `confianca` and `n_modelos_acordo`. In the stored
file, `n_modelos_acordo` holds the number of models with a prediction for the
exercise. The article reports the agreement groups recomputed by
`scripts/21_audita_release.py` in `results/rotulos_revisados.jsonl`, which keep
every predicted topic and move 220 exercises from `unanime` to `maioria`.

## `data/hydration_manifest.jsonl`

One line per exercise, in the same order.

| Field | Content |
|---|---|
| `_id`, `plataforma` | As above |
| `url` | Where `programexbr.hydrate` collects the exercise: the API address for Neps Academy and the exercise page for the other platforms |
| `layout` | Key order of the full record, one of the layouts in `release_files.json` |
| `fields_sha256` | SHA-256 of each text field, as described in the README |
| `line_sha256` | SHA-256 of the full record line, without its line break |
| `sample_ids` | Neps Academy only: the ids of the test cases at collection time, in order |
| `archive_timestamp` | SPOJ Brasil only, for 513 exercises: the timestamp of the Internet Archive copy that matched every hash on December 9th, 2026, which the tool reads first |

## `data/release_files.json`

The SHA-256 of the three files that `scripts/21_audita_release.py` reads from
`release/dados/`. For `exercises.jsonl` it also gives the number of records, the
line break (`\r\n`) and the key order of each layout.

## `data/taxonomy.jsonl`

114 lines, copied byte for byte from the article's dataset: 7 general topics
(`tipo: categoria`), 102 specific topics (`tipo: assunto`) and 5 difficulty
levels (`tipo: dificuldade`). Each line has `_id`, `tipo`, `rotulo`, `categoria`
(the general topic of a specific topic), `id_neps`, `n_exercicios` and `ordinal`
(the order of a difficulty level). The vocabulary is the one of Neps Academy.

## `data/label_runs.jsonl.gz`

59,537 lines, copied byte for byte from the article's dataset, one per answer,
obtained between August 21st and September 8th, 2026.

| Field | Content |
|---|---|
| `_id` | Identifier of the answer |
| `exercise_id`, `model`, `provider` | Exercise, model and how it was accessed (`openai` or `ollama`) |
| `task` | `categoria` (general topics), `assunto` (specific topics), `dificuldade` (difficulty level) or `origem` (from which competition the exercise was taken, asked to `gpt-5-mini` for the 483 exercises of Neps Academy with a source competition, in the memorization check of the article) |
| `prompt_variant`, `run` | The instruction, as options separated by `\|`, and the run number |
| `prediction`, `raw_response`, `parsed_ok` | The labels read from the answer, the answer itself and whether it could be read |
| `tokens_in`, `tokens_out`, `created_at` | Tokens of the prompt and of the answer, and when the answer was stored |
| `batch_id` | Only in the 55,020 answers obtained through the OpenAI API: the batch that produced the answer |
| `temperature`, `prompt_language`, `label_order`, `cardinality`, `given_category`, `labels_out_of_set`, `latency_ms`, `cost_usd` | Only in the 4,517 answers of the models run with Ollama |

## `data/archived_requests.json.gz`

A JSON object with two keys. `line_sha256` maps each model and request id to the
SHA-256 of the archived request line, without its line break. `files` maps
each archived file to its model, its SHA-256, its line break and the ids of its
requests in order. A request id has the form
`{exercise_id}|{task}|{prompt_variant}|r{run}`. Only files with at least one
answer in `label_runs.jsonl.gz` are listed.

## `results/`

`auditoria.json` and `rotulos_revisados.jsonl` are the output of
`scripts/21_audita_release.py` on the article's data, and the article's numbers
come from them. `rotulos_revisados.jsonl` has one line per exercise, with the
predicted `assuntos` and `categorias`, the agreement group, the number of models
available and of models that predicted exactly the same topics, and the model,
instruction and run that produced the prediction.
