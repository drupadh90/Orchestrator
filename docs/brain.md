# Choosing and checking the Orchestrator brain

Select a tier during setup or in Preferences. **Rules only** is the default when setup is skipped. It needs no model and can route explicit requests and summarize stored reports. For reliable targeting on a small machine, use an address such as `@codex`. The smallest local model made frequent routing mistakes in the evaluation below.

| Tier | Model or route | Model download | Context limit | Estimated awake server RAM | Suggested use |
| --- | --- | ---: | ---: | ---: | --- |
| Rules only | Local routing and report logic | None | — | No model server | Direct requests, local summaries |
| Low-end | Qwen3 0.6B Q4_K_M | 396,705,472 bytes | 2,048 tokens | 0.5–1 GB | Simple questions and short plans with supervision |
| Balanced | Qwen3 4B Q4_K_M | 2,497,280,256 bytes | 3,072 tokens | 2.7–3.3 GB | Longer requests and task splits |
| Performance | Qwen3 8B Q4_K_M | 5,027,783,488 bytes | 4,096 tokens | 5.4–6.2 GB | More complex planning with more RAM |
| Connected provider | Eligible tested API model or subscription CLI | None through Orchestrator | Provider-dependent | Varies by provider | External planning with the user's account |

The first local download also needs the Windows x64 CPU runtime. The ZIP is 27,794,999 bytes and the extracted files total 56,513,821 bytes. No model ships in the desktop installer. The suggestion is based on total physical RAM, with thresholds of 3,700, 7,800 and 15,000 MiB for Low-end, Balanced and Performance. Free memory can be much lower. Leave headroom for the desktop, workers and other programs.

## Provenance and memory estimates

Verified 28 December 2026 from the pinned GGUF repositories and their file metadata. The exact filenames, byte counts, immutable revisions and SHA256 digests are in [the asset catalog](../engine/brainassets.py).

| Tier | Pinned file and license evidence | Architecture | Estimated FP16 key/value cache at the context limit |
| --- | --- | --- | ---: |
| Low-end | [Unsloth Qwen3 0.6B GGUF](https://huggingface.co/unsloth/Qwen3-0.6B-GGUF/blob/50968a4468ef4233ed78cd7c3de230dd1d61a56b/Qwen3-0.6B-Q4_K_M.gguf) · [Apache-2.0](https://huggingface.co/unsloth/Qwen3-0.6B-GGUF) | [28 layers, 8 KV heads, 128 dimensions](https://huggingface.co/Qwen/Qwen3-0.6B/blob/main/config.json) | 224 MiB |
| Balanced | [Qwen 4B GGUF](https://huggingface.co/Qwen/Qwen3-4B-GGUF/blob/bc640142c66e1fdd12af0bd68f40445458f3869b/Qwen3-4B-Q4_K_M.gguf) · [Apache-2.0](https://huggingface.co/Qwen/Qwen3-4B-GGUF) | [36 layers, 8 KV heads, 128 dimensions](https://huggingface.co/Qwen/Qwen3-4B/blob/main/config.json) | 432 MiB |
| Performance | [Qwen 8B GGUF](https://huggingface.co/Qwen/Qwen3-8B-GGUF/blob/7c41481f57cb95916b40956ab2f0b139b296d974/Qwen3-8B-Q4_K_M.gguf) · [Apache-2.0](https://huggingface.co/Qwen/Qwen3-8B-GGUF) | [36 layers, 8 KV heads, 128 dimensions](https://huggingface.co/Qwen/Qwen3-8B/blob/main/config.json) | 576 MiB |

The app links directly to the original hosted files. [Apache License 2.0, section 4](https://www.apache.org/licenses/LICENSE-2.0.html#redistribution) permits redistribution subject to conditions including providing the license, retaining required notices and marking modifications. The 0.6B quantization is from Unsloth. Qwen publishes the other two quantizations. The [llama.cpp b13735 release](https://github.com/ggml-org/llama.cpp/releases/tag/b13735) supplies the CPU runtime under the [upstream license](https://github.com/ggml-org/llama.cpp/blob/b13735/LICENSE).

RAM estimates use model bytes plus cache and working buffers. For one sequence, cache bytes are approximately `2 × layers × KV heads × dimensions × context tokens × 2` with keys and values at two bytes each. Q4 describes weight quantization. Actual resident memory depends on mapped weights, prompt length, the CPU backend and OS paging. Balanced and Performance are estimates only.

## Download, privacy and lifecycle

The app writes into the active data folder's `brain` directory. Downloads check free space, stream progress and preserve incomplete transfers in `.part` files. Retrying requests the remaining byte range. A server that ignores the range causes a restart. A mismatched digest removes the bad partial. Only a file matching its expected length and SHA256 can replace the target. Delete removes that model and its partial, leaving the shared runtime available.

The server starts only for local model requests. The worker checks the model and runtime archive before loading, validates extracted files against the pinned archive, and starts one CPU slot on IPv4 loopback with a fresh per-process key. The server uses offline mode, no web UI and a context cap. The [server's structured output interface](https://github.com/ggml-org/llama.cpp/blob/b13735/grammars/README.md) restricts possible replies. The [planner](../engine/planning.py) separately validates action fields and agent IDs. A model cannot authorize a merge, push or deletion. Explicit agent routing remains available if inference fails.

Model downloads contact GitHub and Hugging Face. Local planning sends the request to a server on the same machine. A connected provider may receive prompts, project names, connected capabilities, recent messages and report excerpts. Using a hosted worker can also send data to its provider, even when the planner is local. Forget conversation clears the current project's local chat history. Reports, run logs and providers' own records are separate.

Changing tiers unloads the model. The normal idle timeout is 60 seconds and can be changed in Preferences. On Windows a kill-on-close job ties the server to the Python worker.

## Windows measurements and evaluation

The local run used Windows 11 x64, a Ryzen 5 5600H and 5,996 MiB usable RAM. The model and runtime were downloaded into an isolated test folder and checked against their published hashes. The following working sets are from a Python harness and its real CPU server. They exclude the Rust shell, WebView and any coding agents.

| State | Python harness working set | llama.cpp working set |
| --- | ---: | ---: |
| Before local inference | 17.8 MiB | 0 MiB |
| After the first streamed response | 16.2 MiB | 772.3 MiB |
| After the fifth response | 16.4 MiB | 772.4 MiB |
| One second after unloading to rules | 16.4 MiB | 0 MiB, process exited |

Two integration checks also used the real model. A fresh Service workspace streamed `Hello!` in two chunks in 4.578 seconds, with a server working set of 840.2 MiB. Switching to rules stopped the server. Forgetting the conversation removed both stored messages. A second check launched the frozen worker over JSON-RPC in a temporary workspace. It streamed the same greeting in 4.44 seconds with 890.7 MiB resident. Rules mode then reported asleep with two messages and zero runs. Neither check used a hosted worker.

In the five-request harness the first response including model startup took 6.97 seconds. Four subsequent requests took 0.55–1.14 seconds each. In a separate run, a two-second idle timer also retired the server without an explicit unload. Earlier runs under different desktop load sampled 545.2–893.8 MiB for the server. These resident working sets include mapped pages and should be compared separately from whole-app private-memory measurements.

| Evaluation | Correct action and exact agent IDs | Limitations |
| --- | ---: | --- |
| Canned responses | 33/33 | Checks the scoring and validation path only |
| Low-end, local Q4_K_M | 15/33 (45.5%) | 33.9 seconds with schema-constrained decoding and synthetic context |
| Balanced and Performance | Unmeasured | Only file metadata, licenses and configurations checked |
| Connected provider | Unmeasured | No paid planner requests in this evaluation |

The same examples were used during prompt and schema development. The initial JSON-only local run scored 2/33. The final run used example messages and a schema narrowed by named recipients and available evidence. It still asked unnecessary questions, sometimes confused split work with identical assignments, and once carried an example's logo wording into a clarification during the memory check. Treat the results as a development test, not a held-out accuracy estimate. The scorer checks the action and IDs, without rating the task wording or answer quality. It exercises the local model path directly, bypassing ordinary explicit routing and natural-language shortcuts. No agent was invoked by this evaluation.

## How routing and goals differ

The model may propose `route_task`, `split_task`, `run_agents`, `check_status`, `summarise_reports`, `ask_user` or `reply`. Exact addresses and common questions are resolved locally first. Generated assignments require approval. Malformed or ambiguous responses fall back to an agent choice. Only the user's own request can provide verification paths and commands. Report summaries quote stored facts with IDs. A missing report yields an explicit unknown.

The retry controller uses deterministic checks, task keywords and evidence from the preceding iteration. A worker with a reviewed effort argument can change effort. With the built-in Codex template, mechanical tasks use low, standard tasks medium and difficult tasks high. A retry asks for high effort. The worker stays bound to the approved checkout and account. There is no price feed or automatic model comparison. Workers without a verified effort option receive a revised prompt at their existing settings.

Provider planning is optional. CLI invocation references include [Codex non-interactive mode](https://developers.openai.com/codex/noninteractive), [Claude Code flags](https://code.claude.com/docs/en/cli-reference) and [Grok CLI scripting](https://docs.grok.com/build/cli/headless-scripting). This release has no live subscription-planner accuracy results. Planner output is validated even when the provider already supports structured responses.

## Reproduce

Use a Windows x64 environment with the project's test dependencies. For the last command, replace the path with the active data folder containing the previously downloaded Low-end model and runtime. No weights are fetched by the evaluation script.

```powershell
python -m pytest -q tests/test_localbrain.py
python scripts/brain_eval.py
python scripts/brain_eval.py --root "C:\path\to\Orchestrator-data"
```

Ten offline tests passed for interrupted transfers, range validation, disk and hash checks, deletion, tampered files, streaming, switching, timeout and cancellation. They use a loopback server and a fixture subprocess. The measurements above used the real model and server.
