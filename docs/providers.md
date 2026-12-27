# Text model contracts

These are the documented HTTP contracts for a single text turn. They were
checked against the linked references without submitting prompts or credentials.
Use JSON POST requests with `Content-Type: application/json`. In the table,
`messages` contains one object with `role` set to `user` and `content` set to
the prompt. Bearer authentication means `Authorization: Bearer <key>`.

| Provider and reference | Endpoint | Authentication | Request fields | Text to extract |
| --- | --- | --- | --- | --- |
| [OpenAI Responses](https://developers.openai.com/api/reference/resources/responses/methods/create) | `https://api.openai.com/v1/responses` | Bearer | `model`, `input` as text, [`store: false`](https://developers.openai.com/api/docs/guides/migrate-to-responses) | Aggregate [message text](https://developers.openai.com/api/docs/guides/prompt-engineering) as described below. |
| [xAI / Grok Responses](https://docs.grok.com/developers/grok-4-7) | `https://api.grok.com/v1/responses` | [Bearer](https://docs.grok.com/developers/rest-api-reference/inference) | `model`, `input` as text, `store: false` | Aggregate [message text](https://docs.grok.com/developers/files) as for OpenAI. |
| [Anthropic Messages](https://platform.claude.com/docs/en/api/messages/create) | `https://api.anthropic.com/v1/messages` | [`x-api-key` with a workspace key](https://platform.claude.com/docs/en/manage-claude/api-keys) and [`anthropic-version: 2026-10-21`](https://platform.claude.com/docs/en/api/versioning) | `model`, `messages`, positive `max_tokens` | Join `content[].text` for blocks of type `text`. |
| [Gemini generateContent](https://ai.google.dev/api/generate-content) | `https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent` | [`x-goog-api-key`](https://ai.google.dev/api) | `contents` with one user entry and one `parts` item holding `text` | Join visible `candidates[0].content.parts[].text`, skipping thought parts. |
| [OpenRouter](https://openrouter.ai/docs/api_reference/overview) | `https://openrouter.ai/api/v1/chat/completions` | [Bearer](https://learn.openrouter.ai/courses/first-request/make-a-request) | `model` slug, `messages` | `choices[0].message.content` |
| [Ollama local chat](https://docs.ollama.com/api/chat) | `http://127.0.0.1:11434/api/chat` | [None on loopback](https://docs.ollama.com/api/authentication) | `model`, `messages`, `stream: false` | `message.content` |

For both Responses endpoints, iterate `output` in order. Read only assistant
`message` items and join the `text` fields of their `output_text` content
blocks. Reasoning can appear before the first message.

## Scope and privacy

- Provide text only. Do not register tools, execute generated commands or
  treat a refusal, incomplete turn or missing text as a successful task.
- Built-in providers use fixed endpoints. Custom OpenAI-compatible services
  bind credentials to the configured destination. Never follow redirects with
  credentials, put keys in URLs or include request headers or raw error bodies
  in logs. See [adapter setup](adapters.md) for custom endpoints, opt-in file
  proposals, webhooks and remote task submission.
- Hosted providers receive the prompt and any included references or report
  excerpts. Provider retention policies still apply when response state is off.
  Choose an installed local model for offline use. Ollama can also forward
  requests to [cloud models](https://docs.ollama.com/api/authentication).
