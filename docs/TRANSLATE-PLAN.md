# Translation with no Internet

8 Dec 2026 · approved by the owner: translate texts, documents and web pages with no Internet.

## Summary

OSYR translates between English, Spanish, Catalan, French, German, Italian and Portuguese on the laptop's own CPU.
The engine is **Bergamot**, the one inside Firefox Translations (Marian NMT with int8 models), run as a small
program of the image. Its models are not in the image: each direction is downloaded the first time it is needed,
after the person's yes with the size shown, from Mozilla's servers, and checked against a sha256 pinned in OSYR's
signed code. Pairs without English go through English (two models). The agent reaches it through one line of its `osyr` tool,
and a person with `osyr translate`.

## The engine: three candidates

Measured on the VPS on 8 Dec 2026 (AMD EPYC Zen 2, AVX2, busy: load average 5 to 15 from the 35B and other
work, so these are if anything slow). Spanish to English, ordinary prose; the time is the whole run, starting the
program and loading the model included.

| | Bergamot (Firefox Translations) | Argos Translate (CTranslate2) | Qwen3.5-4B Q4_K_M (llama.cpp) |
| --- | --- | --- | --- |
| What it is | Marian NMT, int8 (FBGEMM), the engine Firefox ships | OPUS-MT models on CTranslate2, in Python | the image's local model |
| In the image | one program, 24 MB (OpenBLAS inside) | Python 3.12 venv of 1.3 GB (torch, stanza, spacy, onnxruntime) | already there |
| Model per direction | 36 to 37 MB (base-memory, v2.0/2.1) | 87 to 285 MB | none more |
| One sentence | 0.2 s | 8.5 s (3 s import, 3 s load) | 4.4 s |
| 500 words | 0.7 s (1 thread) | 28 s (1 thread), 15 s (4) | 58 s (4 threads) |
| 3,000 words | 2.1 s (1 thread) | 167 s (1 thread), 79 s (4) | about 6 min (estimated) |
| Memory | 187 MB | 710 MB | 4.4 GB (the model is loaded anyway) |
| Quality (read by hand) | fluent and faithful; literal on idioms, some gender and tense slips | about the same; one sense error ("tiempo" as time) | the best, most idiomatic |
| Licence | MPL-2.0 (engine and models), MIT parts | MIT, models CC-BY 4.0 | Apache-2.0 |
| Problems seen | two or more threads crash now and then at load: run with one | int8 gives garbage on es-en (float32 needed); pulls CUDA torch by default | slow, and it holds the model the chat needs |

Mozilla's own scores of the twelve models (FLORES-200, COMET22) go from 0.854 (en-es) to 0.889 (en-pt).

**Chosen: Bergamot.** About 80 times faster than Argos and 80 times faster than the 4B on the same text, models eight
times smaller than Argos's, no Python stack, the same engine and models a few hundred million Firefox users run, and
the twelve directions all exist as direct models (Catalan included). Its weakness, the multi-thread crash, costs
nothing: one thread already translates 3,000 words in 2 s here.

**Argos Translate / CTranslate2**: the same job takes minutes; it needs a 1.3 GB Python environment with torch (several GB if pip picks the
CUDA build) that Buildroot does not have; its Spanish model gave garbage with the default int8. Rejected.

**The local LLM** (Qwen3.5-4B, already in the image): a 500-word page takes a minute here and three on the HP 15s (it writes 3.5 to 4 tokens a second there),
while the chat waits for the same model, and a long document would not fit its context. Its quality is better, which
is why it stays for short phrases the user asks it to word in a certain way. It stays the way for what the engine does not
do (a summary in another language, a tone, a language outside the seven): the agent can always answer in any
language itself.

## Speed

- **VPS** (above): 590 to 770 words a second on 500 words, 1,250 to 1,500 on 3,000, one thread, any of the twelve
  directions; through `osyr translate file` on a real 2,988-word `.txt`: 1.9 s of engine, 2.1 s for the whole command.
  A pair through English is two runs: Spanish to French of one sentence, 0.4 s.
- **The HP 15s (i5-1035G1) and other 16 GB laptops with AVX2**: not measured; one core of a 2019 mobile i5 is about as
  fast as one shared core of this VPS, so expect 1 to 3 times these times: a page in 1 to 2 s, a 3,000-word letter in
  2 to 6 s. To be measured on osyr-bench when the image has the engine.
- **No AVX2** (the 2014 laptop): FBGEMM needs AVX2, so the engine does not run there, as the local model does not;
  the command says so before running it (`TRANSLATE_NO_AVX2`). Out of the plan, as the local AI is.

## The models

| Direction | Version | Download |
| --- | --- | --- |
| es-en, ca-en, en-ca, fr-en, en-fr, de-en, it-en, pt-en | 2.0 | 36.7 to 37.3 MB each |
| en-es, en-de, en-it, en-pt | 2.1 | 36.3 to 36.7 MB each |

Each is three files: the model (31.6 MB, int8), its shortlist (4 to 5 MB) and its vocabulary (0.8 MB), not compressed.
All twelve: 442 MB, which is why none is in the image. All 36 files were downloaded on 8 Dec 2026 and matched their
sizes and sha256.

- **Where from.** Mozilla's Remote Settings, the same records Firefox downloads (`translations-models`), on
  `firefox-settings-attachments.cdn.mozilla.net`. The address, size and sha256 of every file (and of its unpacked
  content, when it comes compressed) are pinned in `/usr/share/osyr/translate/catalog.json`, which is part of
  OSYR's code: it changes only through a signed code update or a new image. A download whose bytes do not match is
  deleted (`MODEL_BAD_CHECKSUM`); nothing is trusted from the server but the bytes.
- **When.** Only when a translation needs a direction that is not here. The command answers `CONFIRM_REQUIRED`
  with the size in MB and what it is for ("Spanish to English: 21 MB, downloaded once from Mozilla"); the chat
  asks the person; only after the yes is anything downloaded, and the translation then runs in the same command.
  `osyr translate get <from> <to>` downloads ahead of time (asked the same way); `list` shows what is here;
  `remove` deletes.
- **Where to.** `~/.local/share/osyr/translate/<from><to>/` (the model, the shortlist, the vocabulary, the engine's
  `config.yml` and `ready`, written last). Each person has their own; no administrator rights are needed. Not in the
  image: the image stays the same size, and a person who never translates downloads nothing.
- **Pivot.** `ca → fr` is `ca → en` then `en → fr`: the question names both models and their total.

## What was built

- **`osyr translate`** (`osyr/translate.py`):
  - `text --to <lang> [--from <lang>] <words> | --text "..."`: the language is found by its commonest words when
    `--from` is not given (`TRANSLATE_UNKNOWN_LANGUAGE` when it cannot be told); a text already in the target
    language comes back as it is.
  - `file <path or name> --to <lang>`: `.txt`, `.md`, `.docx`, `.odt`, read with the Documents application's own
    readers (Falken's `docodf`: hidden and white text of a Word file left out, as Documents does). Each heading, list
    item, paragraph and table cell is translated apart and put back in its place; the result is a new file beside the
    original, `<name>.<lang>.<ext>` (a `.docx` becomes `.odt`, written with `docodf`), never over a file that is
    there (`<name>.<lang> (2).<ext>`). Bold, italics and links inside a paragraph are lost; the answer says so (`lost`). The
    translation is written back as text: Markdown marks in it are escaped (`.md`) or swapped for look-alikes (`.odt`),
    so a translation never becomes bold or a link. A file in a login place (zones.LOGIN, e.g. `~/.config/sway/config.d`)
    is refused: a new file there would act later, out of sight.
  - `page --to <lang> [--more] [--window]`: the page on show, read through the browser application's `read` (the
    same text, cut the same way), its title and text translated. In the chat by default; `--window` opens a window
    of its own (foot with `less`) beside the browser; its text is in a private file of the session that the window
    deletes when it closes, never written when there is no screen.
  - `list`, `get <from> <to>`, `remove <from> <to> | all`.
- **Downloads**: the engine and AVX2 are checked before a download is offered (no 37 MB for a computer that cannot
  run them). Each file stops past the catalog's size; redirects only to https and to the catalog's hosts; any failure
  (cut, too big, bad sha256) leaves nothing of the direction behind.
  - Languages by code or by name in any of the seven (`inglés`, `English`, `anglais`).
- **The engine call**: one `translator-cli --model-config-paths <dir>/config.yml --cpu-threads 1` per direction and
  command (`OPENBLAS_NUM_THREADS=1`), the text on stdin with its blocks joined by blank lines (the engine keeps them
  exactly: one run for a whole file); when the number of blocks that comes back differs, each block is run alone.
  The config is Mozilla's own (`bergamot-mode: wasm`, greedy, `int8shiftAlphaAll`, the shortlist). One thread: with
  two or more the engine crashed at load in up to 9 of 20 runs on 3,000 words.
- **The agent**: one line of the `osyr` tool (`translate text|page|file <path> --to <lang>`; the text to translate
  goes in the tool's existing `text` field), no tool of its own. It runs the osyr command, so it gets the same questions: `translate text` and `translate page` only read (no question);
  `translate file` writes a new file (asked, as any change); a download is always asked, with its size. The text
  travels apart from the command, as `app type`'s, so line ends and quotes stay. A translated page is outside
  content: the turn is tainted, as after the browser's own read (rules 1.2 and 1.3), and with a remote provider the
  person is asked before the page's translation is sent to it; `--window` taints the turn too. Fixed prompt,
  measured on 9 Dec with the 4B's own template (the image's llama-server, `/apply-template` + `/tokenize`): the line
  costs **63 tokens** (without applications 2,682 → 2,745; with them, `named`, 5,856 → 5,919); the separate tool it
  replaces cost 175.
- **Traces** (docs/TRACES.md): tools.log keeps, for each translation, `from`, `to`, whether it went through English,
  blocks, characters, words, the engine and the seconds; for each download the direction, its bytes or the failure's
  code; when the engine fails, `translate engine` `fail` with `exit=<n>` or `signal=<n>`. Never a text, a file name
  or an address.
- **Tests**: `tests/translate_cases.py` (64): language detection, the route, the question before a download with its
  size, a wrong token, a bad checksum, the real engine path with a stand-in `bergamot` (its config, its arguments,
  blank lines kept, the pivot as two runs), the fake engine, the four kinds of file (structure kept, never over a
  file, the original untouched), the page (and the window with no screen, no page open), traces with no text, and
  the chat's line (the text field, the page tainted with or without a window, asked about for a remote provider);
  since the review of 9 Dec also: a real private file refused, a login place refused, Markdown escaped and links
  reported, the window's file deleted, no-engine and no-AVX2 before any download, too big, an uncompressed download,
  redirects, an engine crash traced, and the generated Buildroot `.config` (both packages `=y`).
- **Bench**: six wordings families `translate-text|page|file-es|en` (12 wordings each, bench/wordings/README.md);
  the bench always runs the fake engine (`OSYR_TRANSLATE_ENGINE=fake`) with the family's phrase table.

## Not done yet

- **The engine in the image**: `package/bergamot-translator` (mozilla/translations `69c16b7`, `inference/`, only its
  seven needed submodules as pinned GitHub archives, x86-64-v3, PCRE2 and `package/osyr-openblas`;
  `BR2_PACKAGE_BERGAMOT_TRANSLATOR=y` in the defconfig). **Built by Buildroot on 9 Dec** in a scratch output
  (`make bergamot-translator`, OSYR's own toolchain): `/usr/bin/translator-cli`, **24 MB** stripped, needing only libc,
  libstdc++ and libpcre2. It translated es→en with the real model: 3,000 words in 1.9 s, 189 MB (the native build:
  2.0 s). No image has been built with it yet; until one is, `osyr translate` answers `TRANSLATE_NO_ENGINE`. The build
  needed three things: a stand-in `.git` for marian's revision header, a static FBGEMM (`BUILD_SHARED_LIBS=OFF`), and
  OpenBLAS with LAPACK (FAISS calls `sgeqrf_` and `dsyev_`). It now stops if `cblas_sgemm` does not link; otherwise
  the program would abort at the first sentence without a word.
- **OpenBLAS**: Buildroot's `openblas` cannot be chosen for OSYR's generic x86_64 (it needs a CPU variant in the
  target architecture; `make defconfig` dropped the engine without a word, found by the review of 9 Dec). OSYR builds
  its own, `package/osyr-openblas`: OpenBLAS 0.3.34 static with `DYNAMIC_ARCH=1` (kernels for every x86_64, chosen at
  run time). Only the AVX2-and-up kernels are built (Haswell, Zen, Skylake-X, Cooper Lake, Sapphire Rapids): the
  translator needs AVX2 anyway, and with every kernel the program was 35 MB. BLAS and LAPACK in C, one thread,
  nothing installed on the target.
- **Licences** of what goes into `translator-cli`, each file in the package's `LICENSE_FILES`: MPL-2.0 (bergamot
  inference), MIT (marian, intgemm), Apache-2.0 (ssplit-cpp, sentencepiece), BSD-3-Clause (FBGEMM, cpuinfo,
  googletest, fetched only), Zlib (asmjit), BSD-3-Clause (OpenBLAS). ssplit's `nonbreaking_prefixes` (LGPL-2.1) are
  data, not installed.
- **Checked for real** on the VPS (8 Dec): the command with the real `translator-cli` and the pinned catalog: the
  question with its 37 MB, the download from Mozilla and its checks, text, a pivot, a 3,000-word file.
- The bench families have not been run on a model. With a scripted model (`bench/scripted_model.py`) `translate-text-es`
  and `translate-file-es` pass end to end in the bench's session; the `page` families cannot pass there yet because the
  browser does not open pages in that session (the existing `browser-read-en` fails the same way).
- Formatting inside a paragraph (bold, italics, links) is not carried over: Bergamot's HTML mode could keep it
  (`<b>`, `<i>`), to be tried.
- PDF files: Documents reads them (`pdftotext`); translating them into a `.txt` is a small step if asked for.
- Other languages: Firefox has more directions (nl, pl, sv, ro, ...); adding one is a line in the catalog.
