# Wordings: the same request asked in many ways

Not part of the benchmark (`bench/tasks`): a measurement of one thing. Carlos, 4 Dec 2026: the order may be "show me
the note", "I want to see the note", "can I see it?"; the agent and the model must understand all of them, with no
fixed phrases. Nothing in OSYR matches words (the model chooses the command), so how often that works is a number
to measure for each model, not something to assume.

- One family per request and language (`notes-<request>-<es|en>.toml`): the same four notes, twelve wordings, and
  the checks of the task format (`docs/BENCH-TASK-FORMAT.md`). With no slots, the twelve variants of a family are
  its twelve wordings, each once.
- The wordings were written by a model that knew the requests and the notes but not OSYR's commands nor their
  descriptions (4 Dec 2026), so that they are not made to fit them; the first three of `notes-show-es` are Carlos's own.
  They are never training data (`split = "heldout"`), and the descriptions the model reads are not tuned on them.
- Eleven requests: see a note (`show`), be told what it says (`read`), add to a list (`add`), a new note
  (`create`), take an item out (`remove`), change a fact (`change`), delete a note (`delete`), take back the last
  change (`undo`, second turn), note something down without saying where (`jot`), find a fact in some note
  (`find`), close the window (`hide`, second turn).

```
bench/run.py --model models/Qwen3.5-4B-Q4_K_M.gguf --tasks bench/wordings --variants 12 --runs 1 --jobs 3 --label wordings-4B
```

The report (`build/bench/<label>/report.md`) gives the share of wordings understood per family.
