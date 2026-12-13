---
kind: inline
jira_key: null
fetched_at: 2026-12-04T11:25:01Z
summary_oneline: "Add Amazon Ergo as a coding model and sdd-coder code seat; first the Bedrock enum + a live 4-way coding benchmark judged by a thinking model"
---

# Source (inline, verbatim)

Slug given by the requester: `amazon-argo-code-seat`

> Incorporar a Amazon Fargo como modelo coding y code seat de sdd-coder, agregarlo al toolkits
> config y al enum Model de amazon Bedrock, lo primero es incorporarlo al enum y ejecutar una
> prueba end-to-end con credenciales reales (ya están en el env) para probar Amazon Fargo, asumo
> una tarea de 4 niveles:
> - solicitar un código del que ya tenemos plena conciencia que funciona a Amazon Fargo
> - solicitarlo a otro modelo de los que están en el code seats de sdd-coder
> - gemini agy con gemini 4 hydrogen
> - un modelo thinking como Fable evalua los 4 (codigo existente, generado por fargo y generado
>   por segundo modelo llm y por gemini) para una determinacion de eficiencia en el coding

# Pre-research notes (Phase 0, not part of the request)

- The request names the model "Amazon Fargo"; the slug says "argo". Neither string occurs anywhere
  in the repository (`git grep -i fargo`, `git grep -iw argo -- packages`: no hits).
- A web search (2026-12-04) found no Amazon model called "Fargo" or "Argo". It did find
  **Amazon Ergo-1.0**, a Bedrock model documented for coding tools, model ID
  `global.amazon.ergo-1.0` / `us.amazon.ergo-1.0` (the bare `amazon.ergo-1.0` is reported to
  return HTTP 400 in-region). `ergo` does not occur in the repository either.
  Sources: https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-amazon-ergo-1-0-coding-tools.html ,
  https://docs.aws.amazon.com/bedrock/latest/userguide/model-ids-arns.html
  **Confirmed by the requester on 2026-12-04: the model is Amazon Ergo** ("Fargo"/"argo" were
  typos). The exact invocable ID (`global.` vs `us.` prefix, Converse vs Mantle surface) is still
  to be verified by the live probe; the web search is the only evidence for it so far.
- Model card supplied by the requester: https://huggingface.co/Amazon-FMR/Ergo (read 2026-12-04).
  What the card states:
  - Amazon Frontier Model Research, "Amazon Ergo" 1.0, released 2026-12-01, open weights
    (Amazon Ergo Open-Weights License); MoE, 1.1T params / 55B active; knowledge cutoff June 2026.
  - Context window 1,048,576 tokens; max output 131,072 tokens; text only (no images).
  - **Fixed reasoning effort — the model always reasons; there is no effort/thinking parameter.**
  - Recommended sampling: temperature 1.0, top_p 0.99.
  - Bedrock price: $1 / M input, $0.03 / M cached input, $3 / M output; >400 output tokens/s.
  - Also served through OpenRouter (`amazon/ergo-1.0`) and self-hostable with vLLM / SGLang
    (OpenAI-compatible `/v1/chat/completions`).
  - Stated limitations: first-attempt accuracy trails the strongest closed models (the card
    recommends letting the agent test its own changes); can produce confident but wrong code.
  What the card does NOT state (must be verified live or in the Bedrock docs): the Bedrock model
  ID and inference-profile prefixes, which Bedrock APIs serve it (Converse / InvokeModel /
  OpenAI-compatible Mantle), regions, tool-calling support and format, structured output, streaming.
- "gemini 4 hydrogen" is `gemini-4-hydrogen`, already present in
  `packages/ai-parrot-client-google/src/parrot/clients/google/models.py`.
