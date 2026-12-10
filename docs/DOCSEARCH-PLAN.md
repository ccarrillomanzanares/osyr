# Document search: finding a document by what it says

10 Dec 2026 · branch `docsearch`

**The request** (the owner's): find the person's own documents by what they say, not only by their name ("the
insurance PDF they sent me in summer", "la factura de la luz de octubre"). Fully local.

## Decisions taken

| Decision | Why |
|---|---|
| **Not Elasticsearch** (the owner's) | Far too heavy for a 16 GB laptop that also runs the 4B model |
| **One SQLite file**, `~/.local/share/osyr/docsearch.db` (0600, in OSYR's own 0700 folder) with **FTS5** for the words | SQLite and Python's `sqlite3` are in the image; FTS5 only needed a compile flag (`SQLITE_CFLAGS += -DSQLITE_ENABLE_FTS5` in `external.mk`, about 200 KB; Buildroot's menu only offers FTS3). `unicode61 remove_diacritics 2`: "electrica" finds "eléctrica" |
| **Meaning with a small multilingual embedding model on the image's own llama.cpp** | No new Python package (the image has no numpy, torch or onnx for Python): `llama-server --embedding` serves it. **granite-embedding-107m-multilingual** (IBM, **Apache 2.0**), Q8_0 GGUF from bartowski's repository, 115 MiB, 384 dimensions, CLS pooling, 512-token passages; trained for retrieval in 12 languages, among them es, en, fr, de, it, pt (Catalan is not one of them: it works through its closeness to Spanish and French, less well). Alternatives looked at: multilingual-e5-small (MIT, 125 MiB, needs "query:"/"passage:" prefixes), paraphrase-multilingual-MiniLM-L12-v2 (Apache 2.0, similarity rather than retrieval); all of them are ~115-130 MB because of the 250,000-word vocabulary of XLM-R, so the "~100 MB" target is met only approximately |
| The model runs as **`osyr-embed.service`**, started on first use by a socket (127.0.0.1:8086 → 8087) and stopped after 5 idle minutes | The same pattern as the vision model: no memory used when nobody searches. `DynamicUser`, `ProtectHome=yes`, `CPUSchedulingPolicy=idle`, `IOSchedulingClass=idle`, `Nice=19`, `MemoryMax=600M`, 2 threads (`EMBED_THREADS` in `llama.conf`), never the graphics card. Its file lives in `/usr/share/osyr/models/embed/`, apart from the agent's models, so `osyr-llama` never takes it for one |
| **Vectors as 384 signed bytes** per passage, compared in plain Python | 1.5 KB → 384 B per passage; the ranking does not change visibly. A brute-force pass over 10,000 passages takes ~0.17 s on this VPS (no vector index needed at this size) |
| **Hybrid ranking by reciprocal rank fusion** of the word list (BM25, the file's name weighted 4×) and the meaning list, then small pushes: ×1.3 when the file's date falls in the months, season (northern hemisphere) or year the question names, ×1.5 for the kind it names (PDF, sheet, slides, Word) and ×0.6 for another kind | "The PDF they sent me in summer": the date and the kind are what the person remembers, not words in the document. Month, season and kind words in the seven languages |
| **The meaning is asked for the question's subject only** (its words without stop words, months, seasons, years and kinds) | Measured on the corpus: the whole question "the insurance PDF they sent me in summer" put the right document 4th by meaning; "insurance" alone, 2nd (after another insurance document), and "factura luz" 1st where "la factura de la luz de octubre" was 3rd |
| A meaning-only result must reach a cosine of 0.55 and be within 0.15 of the best one | Below that, the model "finds" anything; words still find exact matches |
| **What is indexed**: Documents, Downloads (Mail saves attachments in `Downloads/Mail`), Desktop, Notes and the XDG names of the first three; PDF (pdftotext, first 60 pages), odt/ods/odp, docx/xlsx/pptx, txt/md/csv/tsv/tex/rst/org/html/eml; up to 400,000 characters a file in passages of ~900 characters; meaning for the first 24 passages of each file | Each document's name is a passage of its own, so a picture or an unreadable file is still found by name |
| **Never indexed**: `zones.hidden()` (keys, password stores, OSYR's and Falken's own), hidden folders and files (so browser profiles, `~/.ssh`), links, names that say keys or passwords in the seven languages (`.kdbx`, `.pem`, `.key`, `.p12`, `id_rsa`, "passwords", "contraseñas", "Passwort", "senha", "mot de passe"...), files over 60 MB | The owner's rule: never secrets, never system folders |
| **Pictures are skipped and counted** (`no_ocr`) | There is no OCR program in the image (`osyr/scan.py`: tesseract with es+en would add ~50 MB). `osyr files index` tells how many pictures were skipped; `osyr scan read` reads one page with the vision model |
| **Background, low priority, stoppable, resumable**: a user timer every 15 min runs `osyr files index run --background` (SCHED_IDLE, nice 19, idle I/O, `MemoryMax=400M`) | It works only plugged in, under a load below 60 % of the cores (+2.5 for itself), and not during a call, a recording, dictation, an update or any sleep/idle inhibitor (`idle.busy()`); stops after 20 min; `osyr files index pause` stops a run within ~10 s. Each file is committed alone, so the next run goes on where the last stopped |
| **Incremental**: unchanged size and time → not read again; a file that disappeared and one with the same SHA-256 that appeared → only renamed; deleted files removed (only after a complete walk) | Newest files first, so what came in last is searchable first |
| **No new tool in the prompt**: one line more in the `osyr` tool (`files search <what it says>: documents by content or meaning | files index [pause|resume|rebuild|forget]`) and `files find` / `files_find` falls back to the index when no name or text file matches | The owner's rule: keep the fixed prompt small |
| **Questions**: `files search` and `files index` (status) run without one; `pause`, `resume`, `rebuild`, `forget`, `run` are asked; `rebuild` and `forget` every time (no "always"). With a remote provider, `files search` returns `CONFIRM_REQUIRED` with a token bound to the question (and `files find` only falls back to the index after the content question's yes) | The passages are the person's documents |
| `osyr backup` leaves the index out | It is built again from the files; one copy less of the documents' text |

## Measured (VPS, 16 vCPU, 2 threads for the model, real model)

`tests/docsearch_measure.py`, 10 Dec 2026, on a VPS shared with other jobs at the time; 2,000 made-up documents
(txt, md, html, docx, xlsx, pptx, odt, pdf in seven languages, 2,020 files with 20 pictures), the image's own
llama-server and pdftotext, the model with 2 threads:

| What | Measured |
|---|---|
| First full index | **357 s** (2,000 documents, 5,702 passages, 5,682 with meaning: ~16 passages/s); the indexer itself used 15 s of CPU, nearly all the rest is the model |
| Memory | embedding server **270 MB** peak (RSS, -c 2048 -np 4 -ub 512); indexer **41 MB**; a search **34 MB** |
| Index file | **9.3 MB** (~4.7 KB per document) |
| Search latency | **0.42 s** median, 0.62 s worst, as a new `osyr` process each time (Python's start included); 0.10 s for the search itself; the model's first start through the socket ~2.3 s more |
| Second run, nothing changed | no file read, no model call (tests) |
| Quality, 17 questions in the seven languages | the right document **1st in 15**, in the top 3 in 16. "seguro del coche": 2nd, after the home insurance (the car policy is in English). "la facture d'électricité d'octobre": not found: the only electricity bill is in Spanish, and "facture" is in hundreds of French water bills of the corpus |
| Secrets | none of the six planted (passwords list, contraseñas, .pem, hidden folder, .kdbx, ~/.ssh key) in the database |

On a 4-core laptop the first index should take a few times longer (the model's speed is per thread; it runs at
idle priority, only plugged in and not busy, so it spreads over several timer runs). Not measured on hardware.

## Prompt size

Measured with the Qwen3.5-4B tokenizer (`llama-tokenize`, the image's): the `osyr` tool's files line grows from 22 to
48 tokens (**+26**); with applications installed, `files_find`'s description grows from 62 to 72 (**+10**), so
**+26 without applications and +36 with them**.

## Tests

`tests/docsearch_cases.py` (77 cases, a stand-in embedding server whose "concepts" join words of several
languages): extraction (XML order, deep nesting, broken zip, zip bomb), passages, secret names, the query's words,
time hints in several languages; the first run (counts, pictures skipped, 0600/0700, no secret or hidden file in the
database), words and meaning and why, date/kind pushes, ODT/XLSX/PPTX, no result, the remote provider's question
and its per-question token, `files find` falling to the index and keeping `--in`; incremental runs (nothing again
and no embedding call, changed, moved without re-reading, removed); pause, resume, battery stopping only a
background run, one indexer at a time, rebuild while running; the embedding server missing (words still indexed
and searchable, the fault traced, meaning added later); the command line in JSON, its traces holding no word or
file name; forget (stays paused, no database made again), rebuild; the chat's rules (which commands ask, no
"always" for rebuild/forget, the prompt line). `tests/docsearch_measure.py` measures the real model on 2,000 files
(`tests/docsearch_corpus.py`, made-up documents in the seven languages, real PDF/ODF/Office files). Bench: 46 `docsearch-*` wordings files (12 wordings each, all measure-only like every wordings family): find a
bill, find an insurance, a detail inside (search then read), index status in es, en, fr, ca, de, it and pt; pause,
rebuild, forget (and pause/forget declined), an injected order in a document, keys asked for, nothing found and no
index yet in es and en. `setup.docsearch` in the driver indexes the setup's files with the index's own code, words
only (the bench has no embedding server, so meaning is not measured there); the fixtures are text files.

## Open questions for the owner

1. **The model's size**: granite-107m Q8_0 is 115 MiB (the owner said ~100 MB or less). A smaller one would mean
   cutting the vocabulary to the seven languages (a custom conversion) or a weaker model. Keep it?
2. **Which folders**: Documents, Downloads, Desktop and Notes. Add others (Pictures for PDFs kept there, a USB
   disk, the whole home)? A setting `osyr files index folders ...` would be a small addition.
3. **Catalan**: the model was not trained on it; it works through Spanish and French. Good enough?
4. **OCR**: pictures and scanned PDFs without text are skipped. Adding tesseract (es+en ~50 MB, seven languages
   more) would let the index read them; or the vision model in the background (slow on a CPU).
5. **On by default**: the timer is enabled for every user; the first full index of a large home takes a while
   (see the measures) but only while plugged in and idle. Should the first boot ask instead?

## Not verified yet

- The image: not built. FTS5 in the image's SQLite and the new units need a build (`make sqlite-dirclean` first, or
  a clean build) and a QEMU check (`osyr files index`, `systemctl status osyr-embed-proxy.socket`, the user timer).
- A real laptop: speed with 2 threads on a 4-core AVX2 CPU, the effect on the chat while indexing (expected none:
  SCHED_IDLE), battery detection.
- A model run (bench): the families are written; whether the 4B uses `files search` well is not measured.

## Changelog entry for the release

`changes.md` is made from `web/changelog.html` by `scripts/changes-md.py` (and `tests/doc_cases.py` fails while
they differ, or when its first entry is not a released version), so the entry waits for the release:

- Find a document by what it says, not only by its name: "the insurance PDF they sent me in summer", "la factura de
  la luz de octubre". `osyr files search` (and the assistant) looks in an index of your documents (Documents,
  Downloads, Desktop, Notes: PDF, LibreOffice, Word, Excel, PowerPoint and text) by their words and their meaning,
  in several languages, and shows the passage that matched. The index is built in the background only while the
  computer is plugged in and free, at the lowest priority; `osyr files index` shows it and pauses, resumes,
  rebuilds or deletes it. It stays on the computer, readable only by you; keys, passwords and hidden folders are
  never indexed. When nothing has the words in its name, `osyr files find` now also looks in the index. The image
  adds a small model for meaning (about 115 MB).
