# Choosing and checking the Orchestrator brain

Select a tier during setup or in Preferences. **Rules only** is the default when setup is skipped. It needs no model and can route explicit requests and summarize stored reports. For reliable targeting on a small machine, use an address such as `@codex`. The smallest local model made frequent routing mistakes in the evaluation below.

| Tier | Model or route | Model download | Context limit | Estimated awake server RAM | Suggested use |
| --- | --- | ---: | ---: | ---: | --- |
| Rules only | Local routing and report logic | None | — | No model server | Direct requests, local summaries |
| Low-end | Qwen3 0.6B Q4_K_M | 396,705,472 bytes | 2,048 tokens | 0.5–1 GB | Simple questions and short plans with supervision |
| Balanced | Qwen3 4B Q4_K_M | 2,497,280,256 bytes | 3,072 tokens | 2.7–3.3 GB | Longer requests and task splits |
| Performance | Qwen3 8B Q4_K_M | 5,027,783,488 bytes | 4,096 tokens | 5.4–6.2 GB | More complex planning with more RAM |
| Connected provider | Eligible tested API model or subscription CLI | None through Orchestrator | Provider-dependent | Varies by provider | External planning with the user's account |

The first local download also needs the Windows x64 CPU runtime. The ZIP is 27,794,999 bytes and the extracted files total 56,513,821 bytes. No model ships in the desktop installer. The picker suggests Balanced on systems with at least 7,800 MiB of physical RAM and Rules only on smaller machines. Selecting a local model always requires an explicit download. Free memory can be much lower. Leave headroom for the desktop, workers and other programs.

## Provenance and memory estimates

Verified 28 December 2026 from the pinned GGUF repositories and their file metadata. The exact filenames, byte counts, immutable revisions and SHA256 digests are in [the asset catalog](../engine/brainassets.py).

| Tier | Pinned file and license evidence | Architecture | Estimated FP16 key/value cache at the context limit |
| --- | --- | --- | ---: |
| Low-end | [Unsloth Qwen3 0.6B GGUF](https://huggingface.co/unsloth/Qwen3-0.6B-GGUF/blob/50968a4468ef4233ed78cd7c3de230dd1d61a56b/Qwen3-0.6B-Q4_K_M.gguf) · [Apache-2.0](https://huggingface.co/unsloth/Qwen3-0.6B-GGUF) | [28 layers, 8 KV heads, 128 dimensions](https://huggingface.co/Qwen/Qwen3-0.6B/blob/main/config.json) | 224 MiB |
| Balanced | [Qwen 4B GGUF](https://huggingface.co/Qwen/Qwen3-4B-GGUF/blob/bc640142c66e1fdd12af0bd68f40445458f3869b/Qwen3-4B-Q4_K_M.gguf) · [Apache-2.0](https://huggingface.co/Qwen/Qwen3-4B-GGUF) | [36 layers, 8 KV heads, 128 dimensions](https://huggingface.co/Qwen/Qwen3-4B/blob/main/config.json) | 432 MiB |
| Performance | [Qwen 8B GGUF](https://huggingface.co/Qwen/Qwen3-8B-GGUF/blob/7c41481f57cb95916b40956ab2f0b139b296d974/Qwen3-8B-Q4_K_M.gguf) · [Apache-2.0](https://huggingface.co/Qwen/Qwen3-8B-GGUF) | [36 layers, 8 KV heads, 128 dimensions](https://huggingface.co/Qwen/Qwen3-8B/blob/main/config.json) | 576 MiB |

The app links directly to the original hosted files. [Apache License 2.0, section 4](https://www.apache.org/licenses/LICENSE-2.0.html#redistribution) permits redistribution subject to conditions including providing the license, retaining required notices and marking modifications. The 0.6B quantization is from Unsloth. Qwen publishes the other two quantizations. The [llama.cpp b13735 release](https://github.com/ggml-org/llama.cpp/releases/tag/b13735) supplies the CPU runtime under the [upstream license](https://github.com/ggml-org/llama.cpp/blob/b13735/LICENSE).

RAM estimates use model bytes plus cache and working buffers. For one sequence, cache bytes are approximately `2 × layers × KV heads × dimensions × context tokens × 2` with keys and values at two bytes each. Q4 describes weight quantization. Actual resident memory depends on mapped weights, prompt length, the CPU backend and OS paging. The table gives planning estimates. The [Windows trials](#04-routing-trials) below include working sets measured after inference.

## Download, privacy and lifecycle

The app writes into the active data folder's `brain` directory. Downloads check free space, stream progress and preserve incomplete transfers in `.part` files. Retrying requests the remaining byte range. A server that ignores the range causes a restart. Pause keeps the partial. Cancel deletes it. A failed SHA256 check moves the entire partial to a unique `.part.<id>.quarantine` file in the same directory. Retry starts from zero. Quarantined files are never loaded or resumed and may be removed manually to free space. Network reads time out after 120 seconds. Transient failures retry up to five times after 1, 2, 4, 8 and 16 seconds. Only a file matching its expected length and SHA256 can replace the target. Delete removes that model and its partial, leaving the shared runtime available.

A verified badge requires a matching digest. The worker caches hashes in memory while file identity, size and timestamps match. It checks the extracted directory against the verified archive and can rebuild it automatically. If the previous folder may contain unknown files it moves that folder aside before extraction. **Repair** on an installed tier rechecks the model bytes and downloads a replacement only if the file is missing or damaged. **Repair runtime** compares every extracted byte with the archive and rebuilds a damaged directory. A short, redacted diagnostic log lives in `brain/brain.log`. Generation failures include the server error, recent stderr and the exit code when available.

The b13735 CPU archive contains 29 DLLs used by the extraction step plus the server executable. Inspecting their PE imports showed references to `msvcp140.dll` in 28 files, `vcruntime140.dll` in 29 and `vcruntime140_1.dll` in four. The archive omits these Microsoft DLLs. The desktop checks System32 for all three. For a missing dependency use the [Microsoft Visual C++ v14 Redistributable guide](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist?view=msvc-170), install the x64 package and restart the desktop. The test PC already had those dependencies. A pristine Windows install without them still needs verification.

The server starts only for local model requests. The worker checks the model and runtime archive before loading, validates extracted files against the pinned archive, and starts one CPU slot on IPv4 loopback with a fresh per-process key. The server uses offline mode, no web UI and a context cap. The [server's structured output interface](https://github.com/ggml-org/llama.cpp/blob/b13735/grammars/README.md) restricts possible replies. The [planner](../engine/planning.py) separately validates action fields and agent IDs. A model cannot authorize a merge, push or deletion. Explicit agent routing remains available if inference fails.

Model downloads contact GitHub and Hugging Face. Local planning sends the request to a server on the same machine. A connected provider may receive prompts, project names, connected capabilities, recent messages and report excerpts. Using a hosted worker can also send data to its provider, even when the planner is local. Forget conversation clears the current project's local chat history. Reports, run logs and providers' own records are separate.

For local planning, loading has a separate 90-second deadline. Generation has 70 seconds. Before inference the worker asks the pinned server to render and tokenize the messages, leaves 64 tokens of safety margin and reserves up to 384 output tokens. It prunes older context first. A message that cannot fit with 96 output tokens gets an explicit error instead of a silently truncated instruction. Up to 16 connected worker IDs are available to the grammar when the user names no worker. All generated plans still require review.

Changing tiers unloads the model. The normal idle timeout is 60 seconds and can be changed in Preferences. On Windows a kill-on-close job ties the server to the Python worker.

## Windows measurements and evaluation

The local run used Windows 11 x64, a Ryzen 5 5600H and 5,996 MiB usable RAM. The model and runtime were downloaded into an isolated test folder and checked against their published hashes. These earlier baseline working sets are from a Python harness and its real CPU server. They exclude the Rust shell, WebView and any coding agents.

| State | Python harness working set | llama.cpp working set |
| --- | ---: | ---: |
| Before local inference | 17.8 MiB | 0 MiB |
| After the first streamed response | 16.2 MiB | 772.3 MiB |
| After the fifth response | 16.4 MiB | 772.4 MiB |
| One second after unloading to rules | 16.4 MiB | 0 MiB, process exited |

Two integration checks also used the real model. A fresh Service workspace streamed `Hello!` in two chunks in 4.578 seconds, with a server working set of 840.2 MiB. Switching to rules stopped the server. Forgetting the conversation removed both stored messages. A second check launched the frozen worker over JSON-RPC in a temporary workspace. It streamed the same greeting in 4.44 seconds with 890.7 MiB resident. Rules mode then reported asleep with two messages and zero runs. Neither check used a hosted worker.

In the five-request harness the first response including model startup took 6.97 seconds. Four subsequent requests took 0.55–1.14 seconds each. In a separate run, a two-second idle timer also retired the server without an explicit unload. Earlier runs under different desktop load sampled 545.2–893.8 MiB for the server. These resident working sets include mapped pages and should be compared separately from whole-app private-memory measurements.

### 0.4 routing trials

All three model tiers completed the [GitHub Actions Windows trials](https://github.com/drupadh90/Orchestrator/actions/runs/52706462715) at [commit 1aaf7ab](https://github.com/drupadh90/Orchestrator/commit/1aaf7ab1262ea42d4cad152874c21ffbf8b0e943). Each job used a separate Windows Server 2025 runner. It downloaded the shared runtime and model, paused the transfer, resumed it and verified both artifacts against their pinned hashes before evaluation.

| Tier | Development | Time for 33 | Held out | Time for 17 | Server working set after each set |
| --- | ---: | ---: | ---: | ---: | ---: |
| Low-end | 30/33 | 24.5 s | 9/17 | 12.3 s | 895.7 / 903.4 MiB |
| Balanced | 33/33 | 107.6 s | 11/17 | 58.1 s | 4,294.8 / 2,878.3 MiB |
| Performance | 31/33 | 359.0 s | 12/17 | 182.6 s | 4,527.2 / 4,527.4 MiB |

Each score counts requests where both the action and the target agent IDs matched exactly. Timings cover a full set and exclude downloads. The first set also includes model startup. The memory column gives snapshots in development and held-out order. Peak RAM may be higher. The jobs ran on different hosts, so times and working sets can vary.

The local planner combines constrained decoding with rules for common phrasings. The development examples informed those rules. The [held-out prompts](../scripts/brain_eval.py) use different wording. Performance routed one more held-out request correctly than Balanced, and still missed five. Use an explicit address for important work and check the proposed plan. No agent executed the example tasks. These scores measure routing only.

### Earlier local comparisons

The previous Low grammar scored 15/33 on development. The revised Low planner on the Windows 11 PC scored 30/33 and 9/17, taking 74.4 s and 104.5 s respectively. In a separate trial, the compatible provider adapter used the same Low weights on a real loopback llama.cpp endpoint with an ephemeral key and the standard provider prompt. It scored 2/33 and 2/17 in 94.9 s and 42.0 s. Hosted subscriptions and paid API planners remain unmeasured.

## Local voice calls

A call starts only after microphone confirmation. Windows PowerShell 5.1 hosts the installed [System.Speech recognizer](https://learn.microsoft.com/en-us/dotnet/api/system.speech.recognition.speechrecognitionengine?view=netframework-4.8.1) and [text-to-speech engine](https://learn.microsoft.com/en-us/dotnet/api/system.speech.synthesis.speechsynthesizer?view=netframework-4.8.1) in a disposable local process. No speech model download is required. The default Windows microphone and audio output need a compatible language pack and a voice. The microphone detaches during speech playback and when muted. The call ends after two minutes of inactivity. End call closes the speech process immediately.

Orchestrator keeps audio local and does not save recordings. Recognized text follows the selected planner’s normal privacy and history rules. A Windows smoke test used the installed English recognizer and synthetic audio in memory. It recognized “What is the status of the project”, then exercised mute, synthesis to a null output, unmute, end and process exit. Real microphone input and audible output still need an interactive test.

## How routing and goals differ

The model may propose `route_task`, `split_task`, `run_agents`, `check_status`, `summarise_reports`, `ask_user` or `reply`. Exact addresses and common questions are resolved locally first. Generated assignments require approval. Malformed or ambiguous responses fall back to an agent choice. Only the user's own request can provide verification paths and commands. Report summaries quote stored facts with IDs. A missing report yields an explicit unknown.

The retry controller uses deterministic checks, task keywords and evidence from the preceding iteration. A worker with a reviewed effort argument can change effort. With the built-in Codex and Claude Code templates, mechanical tasks use low, standard tasks medium and difficult tasks high. A retry asks for high effort. The worker stays bound to the approved checkout and account. There is no price feed or automatic model comparison. Workers without a verified effort option receive a revised prompt at their existing settings.

Provider planning is optional. CLI invocation references include [Codex non-interactive mode](https://developers.openai.com/codex/noninteractive), [Claude Code flags](https://code.claude.com/docs/en/cli-reference) and [Grok CLI scripting](https://docs.grok.com/build/cli/headless-scripting). This release has no live subscription-planner accuracy results. Planner output is validated even when the provider already supports structured responses.

## Reproduce

On Windows x64 with the project test dependencies, replace the path with a data folder containing the verified Low model and runtime. The evaluation script reads existing weights. The voice check replaces both audio devices with in-memory inputs or null output.

```powershell
python -m pytest -q tests/test_localbrain.py tests/test_voice.py
python scripts/voice_check.py
python scripts/brain_eval.py
python scripts/brain_eval.py --root "C:\path\to\Orchestrator-data"
python scripts/brain_eval.py --root "C:\path\to\Orchestrator-data" --held-out
python scripts/brain_eval.py --root "C:\path\to\Orchestrator-data" --local-provider
python scripts/brain_eval.py --root "C:\path\to\Orchestrator-data" --local-provider --held-out
```

The [Windows trial workflow](../.github/workflows/brain-trials.yml) runs fresh downloads and both evaluation sets in GitHub Actions. Use that workflow to repeat the three-tier comparison without downloading models to your PC.
