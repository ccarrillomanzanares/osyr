---
id: model-server
title: The local model server and its guard
short: Model server & guard
summary: How llama-server runs the local model under its own account, why every program reaches it through osyr-llama-guard, and how models are chosen, downloaded and measured.
order: 80
kind: piece
files:
  - board/osyr/rootfs-overlay/usr/bin/osyr-llama
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-llama-guard
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama.service
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama-guard.service
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama-guard.socket
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr-llama-wake
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama-wake.service
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama-wake.socket
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama-vision.service
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama-vision-proxy.service
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama-vision-proxy.socket
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-embed.service
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-embed-proxy.service
  - board/osyr/rootfs-overlay/etc/systemd/system/osyr-embed-proxy.socket
  - board/osyr/rootfs-overlay/etc/osyr/llama.conf
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/models.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/gguf.py
  - board/osyr/rootfs-overlay/usr/lib/osyr/osyr/advise.py
  - board/osyr/rootfs-overlay/usr/bin/osyr-gpu-probe
  - board/osyr/patches/llama-cpp/
commands: [ai local, ai gpu, ai advise]
commit: acf38471
---

## Why this piece exists {#why}

The assistant ([[assistant]]) needs a language model, and OSYR runs one on the computer's own processor, so that
nothing you write leaves the computer. The model is run by **llama-server**, a program from the llama.cpp project.
It loads a model file (a `.gguf` file) and answers over HTTP.

[[glossary#llama-server|llama-server]] was built to be run by one person on their own machine. As shipped, it answers anyone who connects, and
it keeps what it has read in **slots** (a slot is one conversation it remembers, so that it need not read the same
text again). Its `/slots` page returns the text of those conversations, and other pages save or load them. On a
computer with several people ([[people-and-homes]]) that is a leak: one person's chat, with their memory notes in it,
could be read by another.

So OSYR does two things. It runs llama-server under an account of its own, with no network and no view of anyone's
home, listening on a private unix socket. And it puts a small program in front, **osyr-llama-guard**, that is the only
door to it. The rest of this chapter shows both, then the two smaller servers (vision and [[glossary#embedding|embeddings]]), then how a
model is chosen, downloaded and measured.

## Starting the server: osyr-llama {#start}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-llama}} is a shell script. It reads
{{file:board/osyr/rootfs-overlay/etc/osyr/llama.conf}}, works out the options and ends by running `llama-server`
(`exec`). One script starts three servers, chosen by its first word: nothing (the agent's model), `vision` or `embed`.

What it decides, in order:

1. **Which model.** `MODEL` in `llama.conf` is either a file name in `/usr/share/osyr/models` (the image's model) or a
   full path (a downloaded one). The function `resolve` looks it up. If the file is missing, the script says so and
   takes the first `.gguf` it finds that is not a vision projector. The projector (`MMPROJ`) is the extra file that
   lets a model look at pictures.
2. **How much context.** `CTX=auto` runs {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/gguf.py}}. The context is
   how many tokens (word pieces) the model can keep in view. `gguf.py` reads only the header of the model file
   (`metadata`), works out how many bytes each token costs in the cache (`model_info`) and picks what fits in RAM, after
   keeping a reserve for the system (`auto_context`). It is capped at 16K tokens below 12 GiB of RAM and 32K above
   (`RESERVE`, `COMPUTE`, `cap` in that function). If the call fails, the script uses 16384.
3. **How many threads.** Writing the answer is limited by memory speed, so `THREADS=auto` is the number of physical
   cores. Reading the prompt (`THREADS_BATCH=auto`) uses all threads but one, so the desktop stays responsive. A cap
   chosen by the person (`CAP_THREADS` in `/etc/osyr/llama-threads.conf`) lowers both, and the battery profile
   (`/run/osyr/llama-power.conf`) can lower them while unplugged.
4. **Processor or graphics card.** `GPU=off` (the default) passes `--device none`. Without that, llama-server would use
   any card it finds, and on a small integrated card that can be slower than the processor.
5. **Two slots.** The agent's server runs with `-np 2 --kv-unified`: slot 0 is the chat's, slot 1 is for everything
   else (look, diagnosis, advice, hardware tests), so a side request does not wipe the chat's already-read prompt. A
   batch of 512 tokens (`BATCH`) is used because llama-server notices a cancelled request only between batches; the
   comment in the script records the measurement behind it.
6. **A stable chat template.** `stable_template` in `gguf.py` rewrites one line of the Qwen chat template, so that the
   earlier answers are always shown the same way. Without it the start of the prompt changes at every message and the
   model reads the whole conversation again.
7. **Saved fixed prompt.** The fixed part of the chat's prompt (instructions and tools) can be saved to disk and
   restored, so the first message does not wait for it to be read. The script allows this only when the computer has
   one person (`one_person`): the saved prompt holds that person's memory notes and lives outside their encrypted
   home. With more people it deletes the saved files, does not give the server a save folder, and the guard refuses both
   saving and restoring. How the files are named, kept and used is in [[model-server#saved-prompts]].

Every server gets `--host <socket path>` (a unix socket, not a port) and `--cache-ram 0`. The second one turns off the
server's in-memory prompt cache, which is shared by all requests and would let one person's prompt be reused for
another's. Before binding, `fresh_socket` removes a socket left by a server that did not end cleanly.

## The account and the sandbox {#units}

The systemd unit {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama.service}} runs the script as
`User=osyr-llama` with `DynamicUser=yes`: systemd creates the account while the service runs and no file of it exists
on disk. The other model units use the same name, so they are one account, and that account is the only one that can
open the servers' sockets.

The unit's settings make the server small and blind:

- `RuntimeDirectory=osyr-llama` with mode `0700` is the folder of the socket, `/run/osyr-llama/llama.sock`. Only that
  account can enter it.
- `RestrictAddressFamilies=AF_UNIX` and `IPAddressDeny=any`: the server has no network at all.
- `ProtectSystem=strict` and `ProtectHome=tmpfs`: the system is read-only and `/home` is hidden. Only
  `/home/.osyr/models` (downloaded models) is shown, read-only (`BindReadOnlyPaths`).
- `DevicePolicy=closed` with `DeviceAllow=char-drm rw`: no devices except the graphics cards' render nodes, in case
  `GPU=on`.
- `Nice=5` and `OOMScoreAdjust=500`: the agent and the desktop come first, and if memory runs out the kernel stops the
  model, not your files. The service restarts by itself (`Restart=on-failure`). It is not started at boot (see "The agent's model on demand").

## The guard: osyr-llama-guard {#guard}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-llama-guard}} is a Python program with no dependencies beyond the
standard library. Nobody else can reach llama-server, so every program (the chat, `osyr` commands, the document
indexer) connects to the guard's sockets in `/run/osyr-llama-guard/`. Those sockets are mode `0666`: anyone may
connect, the guard decides what they may do. Systemd creates and listens on them
({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama-guard.socket}}) and starts the guard on the first
connection; a program that connects before the guard runs simply waits for it.

The guard has its own sandbox ({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama-guard.service}}): same
account, no system calls beyond ordinary ones, `MemoryMax=512M`, no capabilities. It reads requests from every local
program, so it is given as little power as possible.

What it does for each request (`Guard.route` and `Guard.take`, and `Server.handle` around them):

1. **Learns who is asking from the kernel.** On a unix socket it reads `SO_PEERCRED` (`peer_uid_unix`): the kernel says
   the user number of the connecting program, and it cannot be faked. The old TCP port `127.0.0.1:8083` is still
   open in this version for programs written before v0.60; there the guard finds the owner of the connection in
   `/proc/net/tcp` (`peer_uid_tcp`), and refuses root and unknown owners. The socket unit says this port goes away in
   the next version.
2. **Passes only the paths OSYR uses.** The lists are in `multiuser.py` (`GUARD_PATHS`, `GUARD_GET_PATHS`): `/completion`,
   `/v1/chat/completions`, `/tokenize`, `/props`, `/health`, `/slots`, `/apply-template`, `/v1/models`. Anything else is
   refused. Paths with `%`, `//` or `/.` are refused too.
3. **Chooses the slot itself.** The client only says what kind of request it is, in the header `X-OSYR-Slot` (`chat` or
   `side`; `slot_for` in `multiuser.py`). The guard sets `id_slot` and drops `id_slot`, `slot_id`, `n` and `n_cmpl`
   from the request, so a program cannot reach another slot.
4. **Erases a slot when its user changes.** If the person using the slot is not the one who used it last, the guard
   erases the slot and sends the request with `cache_prompt` false, so the model reads from the start. Nothing of A's
   prompt is reused for B, and B's answer time says nothing about A's text. A slot stays with its last user for
   `SLOT_HOLD_SECONDS` (10) after a request, so tiny requests cannot make it flip all the time.
5. **Hides the slots' text.** `GET /slots` is answered by the guard itself with only `id` and `is_processing`
   (`slots_answer`).
6. **Limits saving.** A slot can be saved or restored only on a one-person computer, only to a file named for the
   caller's number (`prefix-u<uid>-<hash>.bin`, and, in v0.72.0, `head-u<uid>-<hash>.bin`; `slot_file_ok`), and only if the caller used the slot last.
7. **Sets limits.** `MAX_CONNECTIONS` is 64 and `MAX_PER_UID` is 16, so one person cannot take every connection.
   A request must arrive within `REQUEST_SECONDS` (60), a body can be at most `MAX_BODY` (48 MB), and a client that
   stops reading for `SEND_SECONDS` (30) is dropped; the connection to llama-server is closed, which stops the work at
   its next batch.
8. **Writes one line to the journal** per request: the user number, method, path and result. Never the content.
   Successful `/health` and `/slots` requests, which programs ask often, are not written (`QUIET`).

:::why
The guard exists because the weak point is not the model but the web server that comes with it, which was not made to
tell people apart. Making llama-server private and putting a small, strict program in front keeps the rule in code
OSYR owns: the kernel says who asks, and the guard decides. The guard also keeps working if llama-server is replaced
by a newer version.
:::

How the clients reach it: {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/llamaclient.py}} gives programs the URL
`http://llama.osyr-guard`, a name that never resolves. A small urllib handler (`GuardHandler`) sends any request for
that name to the guard's unix socket instead of the network, so code that builds ordinary HTTP requests did not need
to change. `urlopen(..., kind="chat")` adds the slot header.

## The saved prompts {#saved-prompts}

The files that `--slot-save-path` points to are the saved states of the chat's fixed prompt. They live in
`/var/cache/osyr-llama/slots`, in the model account's own cache folder, and only while the computer has one person.

- **Names.** `warmup.slot_name` makes `prefix-u<uid>-<16 hex>.bin`: the account's number, then a hash of the model file
  (name and size), the llama.cpp build and the prompt. A new model, a new build or a changed prompt gives a new name, so
  an old state is never loaded for the wrong thing. llama-server takes a bare file name in one folder, so the number is
  in the name, not in a folder. In v0.72.0 a second kind exists, `head-u<uid>-<hash>.bin`,
  the start of the prompt before the first application tool; the chat's side is in [[assistant#saved-states]].
- **What is kept.** At each start, `osyr-llama` lists the `.bin` files, newest first, and removes all but the 3 newest of
  each group (the group is the name without its hash: `prefix-u<uid>`, `head-u<uid>`, and `prefix` for the old names with
  no number). Whole prompts and heads are counted apart, so a flood of one never pushes out the other.
- **Who may ask.** The guard accepts a `save` or `restore` only for a name that `multiuser.slot_file_ok` says is the
  caller's: `SLOT_FILE_RE` allows `prefix` or `head`, then `-u<uid>-`, 16 hex digits and `.bin`.
- **Updates carry it.** A new system image would otherwise start with no saved prompt, and reading it can take minutes on
  a slow laptop. `image.carry_llama_slot` copies the newest prefix and then, only if the prefix went, the newest head
  into the new slot ([[updates#migrate]]).

:::note
**The patch** (v0.72.0). llama-server keeps *context checkpoints* for a slot:
copies of its memory at the end of earlier prompts. As shipped, it kept them when the slot's prompt was replaced by
`/slots/N?action=restore`, by a restore that failed (the slot is emptied) or by an erase. A later request whose tokens matched the new prompt
beyond an old checkpoint could then load the memory of the sequence the slot held before. The patch
{{dir:board/osyr/patches/llama-cpp}} (`0001-server-checkpoints-cleared-with-prompt.patch`, three added lines
`prompt.checkpoints.clear()` in `tools/server/server-context.cpp`) makes the checkpoints go with the prompt. `external.mk`
applies it after the source is unpacked (`LLAMA_CPP_POST_PATCH_HOOKS`, [[build-and-image#externalmk]]). The chat restores saved prompts
into its slot all the time, so it needs this.
:::

## The agent's model on demand {#on-demand}

The agent's llama-server is **not started at boot**, and it has no idle timer of its own (the "stops after 10 min idle" in `llama.conf` is about the vision server). With an outside provider chosen, it would otherwise keep a 2 GB model loaded for nothing. Three small pieces make it load when something needs it and let it go afterwards.

- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-llama-wake}} is a program that does only this: it answers each connection with one line, `ready`, once llama-server answers `/health`, and then keeps the connection. It runs while any connection is open and exits 600 seconds after the last one closed (`Waker.idle`). A holder that sends `R` before it closes says it is done, and if it was the last, the program exits after at least 60 seconds (`MIN_KEEP`), so the model is started at most once a minute however programs connect and let go. One account may hold at most 8 connections (`MAX_PER_UID`, read with `SO_PEERCRED`); the model's own account, the guard, is exempt. If the program is ending just as the guard connects, it answers nothing: the guard tries once more, then refuses the request with 503 instead of sending it to a stopping model.
- {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama-wake.socket}} listens on `/run/osyr-llama-guard/wake.sock`. Its service (`osyr-llama-wake.service`) has `Wants=osyr-llama.service`, while `osyr-llama.service` has `StopWhenUnneeded=yes` and no `[Install]` section: the model runs exactly while the wake program does.
- Who connects: the guard (`--wake`, `wake_model`), once for each request that needs the model, keeping the connection until the answer is over; and, with the local model as the chosen provider, the chat (`hold_model` in `osyr-chat`) and the status bar (`model_hold` in `osyr-status`) through `llamaclient.hold()`. The bar lets go when the provider is changed to an outside one, so the model stops.

What does not wake it: `GET /slots`, and `GET /health` with the header `X-OSYR-Poll` (`urlopen(..., poll=True)`, used by the bar). They are answered 502 while the model is not running, and they never hold a connection to the wake program, so a program that only looks at the model cannot keep it loaded. Since v0.73.0 the same holds for listing the providers: `osyr ai list` and `osyr ai status` ask the local model its name only when it is the chosen provider or already running, and the diagnostic's selftest only looks too (the comment in `llama.conf` lists the exceptions that load it on purpose: the hand-off to the second model, vision on demand, `osyr ai advise`, and the fallback when the outside provider cannot be reached). A task that must stay on this computer (reading a screen with the local model, `osyr ai advise`) simply calls it: the guard wakes it, and 10 minutes after the last use it is gone. `osyr ai local use` and the battery profile restart the model only if it is running (`try-restart`; `power.llama_busy` returns `None`), so a stopped model is not started for a change; it reads the new settings when it next loads.

:::why
The vision and embedding servers already stopped by themselves, with their guard waiting for idle. The agent's model could not do the same, because the bar and the chat look at it all the time and its guard is always there. Separating "someone is using it" (a held connection) from "someone is only looking at it" (a poll) is what lets it stop.
:::

## The vision and embedding servers {#others}

Two smaller servers run only when needed. Both follow the same pattern: a socket in `/run/osyr-llama-guard/` that
systemd listens on, a guard process with a role, and a server behind it on a private socket. When there have been no
connections for a while, the guard exits and the server stops with it (`StopWhenUnneeded=yes`), freeing the memory.

| | Vision | Embeddings |
| --- | --- | --- |
| Used by | `/look` and `osyr ai look`: the model reads a screenshot | document search (`osyr files search`) and its indexer |
| Started by | `osyr-llama vision` | `osyr-llama embed` |
| Units | {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama-vision.service}}, its proxy service and socket | {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-embed.service}}, its proxy service and socket |
| Model | the agent's model plus its projector | the first `.gguf` in `/usr/share/osyr/models/embed` |
| Guard role | `--role vision`, exits after 600 s idle | `--role embed`, exits after 300 s idle |
| Paths passed | `/completion`, `/v1/chat/completions`, `/health`, `/props` | `/v1/embeddings`, `/embeddings`, `/embedding`, `/tokenize`, `/health` |
| Slots | one, context 8192 | none; four passages at a time, 2 threads, never the graphics card |

The vision server exists so the agent's server can stay small. With `VISION=ondemand` (the default) the agent's server
runs without the projector; the vision server loads it only when `/look` is used. The two share the model file in
memory (it is read with `mmap`), so the second only adds the projector. The vision service waits until the server
answers `/health` before it counts as started (`ExecStartPost`), so the guard does not pass a request to a server that
is still loading.

The embedding server turns text into vectors (lists of numbers that are close for texts with similar meaning), which
is how document search finds passages. It runs at the lowest priority (`Nice=19`, idle scheduling), so indexing in the
background never slows the person or the agent, and it has a long start wait (300 s) because on a busy processor it
can take minutes to load. Its guard does not erase or choose slots: it is stateless, and sharing it is intended.

## Choosing and downloading a model: osyr ai local {#models}

The image carries one small model. A bigger one does not fit in the system partition, so downloaded models live in
`/home/.osyr/models`, which also survives image updates. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/models.py}}
is the command `osyr ai local`:

| Command | What it does |
| --- | --- |
| `list` | the image's model (called `small`) and what can be downloaded; `*` marks the one in use |
| `get <id>` | downloads a model (administrator only) |
| `use <id>` | writes `MODEL` and `MMPROJ` in `llama.conf` and restarts the service (administrator only) |
| `remove <id>` | deletes a downloaded model that is not in use |

The list of downloadable models is the table `CATALOG`: today one entry, `large` (a 35-billion-parameter Qwen model,
about 23 GB). Each file has its address, size and `sha256`; the address is pinned to one revision so the file cannot
change under the checksum. `ram_gb` is the memory from which the model is offered.

`get` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/models.py#get}}) checks free space first, then asks for
confirmation (a `--confirm download-<id>` token, so the assistant cannot start a 23 GB download without a person
agreeing). `fetch` downloads to a `.part` file, resumes it with a `Range` request if the connection drops (8 attempts)
and compares the `sha256` before renaming the file. A wrong checksum deletes the file (`MODEL_BAD_CHECKSUM`). `use`
refuses a model that needs more memory than the computer has, unless `--force` is given (`MODEL_TOO_BIG`).

## Graphics card and advice {#gpu}

`osyr ai gpu on` (`gpu_set` in `models.py`) tries the graphics card and keeps it only if it is faster:

1. It lists the cards llama-server can use (`gpu_devices`, from `llama-server --list-devices`; AMD and Intel with
   Vulkan).
2. It takes the processor's saved speed, or measures it.
3. It writes `GPU=on`, restarts the model and waits for it (`wait_ready`).
4. It measures again. If the card is not faster for a simple request (`GPU_SLOWER`), or the model does not start, it
   goes back to the processor. `--keep` overrides the first case.

Since v0.73.0 a measurement that meets a model still loading is not taken as a failure of the card:
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/models.py#measure_when_ready}} treats a 502, a 503 or a refused or
closed connection as "still loading", waits until the model answers `/health` (up to 300 seconds) and measures again,
three tries in all. `osyr ai gpu off`, and the way back to the processor, wait for the model to load again only when it
was running before (`is_loaded`), so a stopped model is not started for nothing; the chat's `/gpu` also waits before
the next question ([[assistant#slash]]).

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/advise.py}} is `osyr ai advise`. `machine` reads the memory, the
processor flags (AVX2) and the cards. `measure` sends one request of about 200 tokens through the guard on the side
slot and reads the reading and writing speed from llama-server's own timings. `request_seconds` turns the speeds
into the wait for "a simple request" (350 tokens read, 100 written); up to `FAST` (15 s) it is comfortable and past
`SLOW` (30 s) a model on another machine is recommended. The function `advise` is pure: it takes the machine and the
speed and returns the options (the small model, the large one, a model on another machine) and the recommended one;
nothing is changed, the person chooses. The measured speed is saved in the person's `ai-speed.json`, and the chat's
read-ahead ([[assistant]]) uses it.

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-gpu-probe}} is a different thing: it asks whether the **display** has a
real 3D driver (`osyr-session` calls it before starting [[glossary#sway|sway]], see [[login-and-session]]), so that sway does not end
up drawing on the processor the model needs. It does not touch the model server.

## What this protects, and what it does not {#limits}

- It keeps one person's prompts from another's: through the slot's owner and erase, the private socket, the hidden
  `/slots` text and the per-person saved prompt names.
- It does not hide that the model is busy: `is_processing` is shown, and another person's request waits for the
  slot.
- Until the old port goes away, any program can still connect to `127.0.0.1:8083`; the guard still tells it apart by
  user number, but it is a weaker door than the unix socket.
