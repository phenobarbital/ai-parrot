# Tool-surface benchmark across providers

Cells: 224 · call cap: 15 · outcomes: PASS = all 4 facts correct (final text or `to_json` payload); WRONG = asserted values, not all correct; GAVE_UP = ended without asserting values; CAP = harness call cap hit.

## By scenario and variant (all models)

| scenario | variant | PASS | WRONG | GAVE_UP | CAP | ERROR | tool calls | failed calls | LLM rounds | tokens | latency s |
|---|---|---|---|---|---|---|---|---|---|---|---|
| happy | atomic | 8/8 | 0 | 0 | 0 | 0 | 4.0 | 0.0 | 5.0 | 8557.0 | 6.8 |
| happy | atomic_guided | 8/8 | 0 | 0 | 0 | 0 | 4.0 | 0.0 | 5.0 | 8552.1 | 6.6 |
| happy | atomic_guarded | 8/8 | 0 | 0 | 0 | 0 | 4.0 | 0.0 | 5.0 | 8582.1 | 6.5 |
| happy | facade | 8/8 | 0 | 0 | 0 | 0 | 2.0 | 0.0 | 3.0 | 4602.0 | 4.2 |
| trap | atomic | 16/24 | 0 | 8 | 0 | 0 | 5.4 | 2.2 | 6.2 | 11186.1 | 7.4 |
| trap | atomic_guided | 24/24 | 0 | 0 | 0 | 0 | 5.4 | 1.2 | 6.2 | 11140.4 | 6.9 |
| trap | atomic_guarded | 9/24 | 0 | 15 | 0 | 0 | 4.9 | 2.2 | 5.7 | 9974.7 | 7.0 |
| trap | facade | 24/24 | 0 | 0 | 0 | 0 | 2.0 | 0.0 | 3.0 | 4357.7 | 4.0 |
| hard_trap | atomic | 0/24 | 0 | 21 | 3 | 0 | 9.8 | 8.8 | 9.6 | 18866.6 | 13.5 |
| hard_trap | atomic_guided | 24/24 | 0 | 0 | 0 | 0 | 6.3 | 2.2 | 7.2 | 13570.6 | 7.8 |
| hard_trap | atomic_guarded | 0/24 | 0 | 24 | 0 | 0 | 4.9 | 2.8 | 5.8 | 9807.4 | 7.9 |
| hard_trap | facade | 24/24 | 0 | 0 | 0 | 0 | 2.0 | 0.0 | 3.0 | 4365.2 | 3.9 |

## By provider (trap + hard_trap)

| provider | scenario | variant | PASS | WRONG | GAVE_UP | CAP | ERROR | tool calls | failed calls | LLM rounds | tokens | latency s |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| claude | trap | atomic | 4/6 | 0 | 2 | 0 | 0 | 6.7 | 3.2 | 6.7 | 17811.5 | 9.2 |
| claude | trap | atomic_guided | 6/6 | 0 | 0 | 0 | 0 | 5.2 | 1.0 | 6.0 | 15235.5 | 6.7 |
| claude | trap | atomic_guarded | 4/6 | 0 | 2 | 0 | 0 | 6.0 | 2.3 | 6.2 | 15929.3 | 8.0 |
| claude | trap | facade | 6/6 | 0 | 0 | 0 | 0 | 2.0 | 0.0 | 3.0 | 5958.7 | 4.3 |
| claude | hard_trap | atomic | 0/6 | 0 | 5 | 1 | 0 | 11.5 | 10.5 | 8.3 | 26325.0 | 15.0 |
| claude | hard_trap | atomic_guided | 6/6 | 0 | 0 | 0 | 0 | 6.2 | 2.2 | 7.0 | 18464.3 | 7.6 |
| claude | hard_trap | atomic_guarded | 0/6 | 0 | 6 | 0 | 0 | 5.3 | 3.0 | 5.8 | 14876.2 | 9.9 |
| claude | hard_trap | facade | 6/6 | 0 | 0 | 0 | 0 | 2.0 | 0.0 | 3.0 | 5915.5 | 4.1 |
| gemini | trap | atomic | 6/6 | 0 | 0 | 0 | 0 | 5.5 | 1.3 | 6.5 | 9139.7 | 7.0 |
| gemini | trap | atomic_guided | 6/6 | 0 | 0 | 0 | 0 | 5.0 | 1.0 | 6.0 | 8489.7 | 6.6 |
| gemini | trap | atomic_guarded | 4/6 | 0 | 2 | 0 | 0 | 6.0 | 2.0 | 7.0 | 10106.2 | 7.4 |
| gemini | trap | facade | 6/6 | 0 | 0 | 0 | 0 | 2.0 | 0.0 | 3.0 | 3497.2 | 4.0 |
| gemini | hard_trap | atomic | 0/6 | 0 | 4 | 2 | 0 | 14.0 | 13.0 | 14.7 | 26939.0 | 20.3 |
| gemini | hard_trap | atomic_guided | 6/6 | 0 | 0 | 0 | 0 | 5.8 | 1.7 | 6.8 | 10142.7 | 7.5 |
| gemini | hard_trap | atomic_guarded | 0/6 | 0 | 6 | 0 | 0 | 5.0 | 3.0 | 6.0 | 7892.5 | 7.2 |
| gemini | hard_trap | facade | 6/6 | 0 | 0 | 0 | 0 | 2.0 | 0.0 | 3.0 | 3541.2 | 4.5 |
| nova | trap | atomic | 3/6 | 0 | 3 | 0 | 0 | 4.8 | 2.3 | 5.8 | 11801.2 | 5.2 |
| nova | trap | atomic_guided | 6/6 | 0 | 0 | 0 | 0 | 5.3 | 1.3 | 6.3 | 13184.0 | 6.2 |
| nova | trap | atomic_guarded | 0/6 | 0 | 6 | 0 | 0 | 3.5 | 2.0 | 4.5 | 8580.8 | 4.9 |
| nova | trap | facade | 6/6 | 0 | 0 | 0 | 0 | 2.0 | 0.0 | 3.0 | 5161.2 | 3.9 |
| nova | hard_trap | atomic | 0/6 | 0 | 6 | 0 | 0 | 8.2 | 7.2 | 9.2 | 19643.3 | 9.1 |
| nova | hard_trap | atomic_guided | 6/6 | 0 | 0 | 0 | 0 | 7.0 | 3.0 | 8.0 | 17538.8 | 7.6 |
| nova | hard_trap | atomic_guarded | 0/6 | 0 | 6 | 0 | 0 | 4.5 | 2.5 | 5.5 | 10636.0 | 6.2 |
| nova | hard_trap | facade | 6/6 | 0 | 0 | 0 | 0 | 2.0 | 0.0 | 3.0 | 5189.0 | 3.5 |
| openai | trap | atomic | 3/6 | 0 | 3 | 0 | 0 | 4.7 | 2.2 | 5.7 | 5992.2 | 8.0 |
| openai | trap | atomic_guided | 6/6 | 0 | 0 | 0 | 0 | 6.0 | 1.7 | 6.7 | 7652.3 | 8.3 |
| openai | trap | atomic_guarded | 1/6 | 0 | 5 | 0 | 0 | 4.2 | 2.3 | 5.2 | 5282.3 | 7.8 |
| openai | trap | facade | 6/6 | 0 | 0 | 0 | 0 | 2.0 | 0.0 | 3.0 | 2813.8 | 3.6 |
| openai | hard_trap | atomic | 0/6 | 0 | 6 | 0 | 0 | 5.7 | 4.7 | 6.2 | 6492.8 | 9.4 |
| openai | hard_trap | atomic_guided | 6/6 | 0 | 0 | 0 | 0 | 6.3 | 2.0 | 7.0 | 8136.7 | 8.6 |
| openai | hard_trap | atomic_guarded | 0/6 | 0 | 6 | 0 | 0 | 4.7 | 2.8 | 5.7 | 5825.0 | 8.3 |
| openai | hard_trap | facade | 6/6 | 0 | 0 | 0 | 0 | 2.0 | 0.0 | 3.0 | 2815.3 | 3.6 |

## By model

| model | scenario | variant | PASS | WRONG | GAVE_UP | CAP | ERROR | tool calls | failed calls | LLM rounds | tokens | latency s |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| anthropic:claude-haiku-5-5 | happy | atomic | 1/1 | 0 | 0 | 0 | 0 | 4.0 | 0.0 | 5.0 | 11858.0 | 5.8 |
| anthropic:claude-haiku-5-5 | happy | atomic_guarded | 1/1 | 0 | 0 | 0 | 0 | 4.0 | 0.0 | 5.0 | 11931.0 | 5.4 |
| anthropic:claude-haiku-5-5 | happy | atomic_guided | 1/1 | 0 | 0 | 0 | 0 | 4.0 | 0.0 | 5.0 | 11870.0 | 6.1 |
| anthropic:claude-haiku-5-5 | happy | facade | 1/1 | 0 | 0 | 0 | 0 | 2.0 | 0.0 | 3.0 | 6332.0 | 4.7 |
| anthropic:claude-haiku-5-5 | hard_trap | atomic | 0/3 | 0 | 3 | 0 | 0 | 8.3 | 7.3 | 9.3 | 26980.3 | 14.0 |
| anthropic:claude-haiku-5-5 | hard_trap | atomic_guarded | 0/3 | 0 | 3 | 0 | 0 | 5.7 | 3.0 | 6.7 | 17459.7 | 10.4 |
| anthropic:claude-haiku-5-5 | hard_trap | atomic_guided | 3/3 | 0 | 0 | 0 | 0 | 6.3 | 2.3 | 7.0 | 18892.3 | 8.3 |
| anthropic:claude-haiku-5-5 | hard_trap | facade | 3/3 | 0 | 0 | 0 | 0 | 2.0 | 0.0 | 3.0 | 5925.3 | 4.0 |
| anthropic:claude-haiku-5-5 | trap | atomic | 1/3 | 0 | 2 | 0 | 0 | 6.3 | 4.3 | 7.3 | 19538.0 | 10.8 |
| anthropic:claude-haiku-5-5 | trap | atomic_guarded | 1/3 | 0 | 2 | 0 | 0 | 5.3 | 2.7 | 6.3 | 16034.7 | 8.9 |
| anthropic:claude-haiku-5-5 | trap | atomic_guided | 3/3 | 0 | 0 | 0 | 0 | 5.0 | 1.0 | 6.0 | 15267.7 | 7.3 |
| anthropic:claude-haiku-5-5 | trap | facade | 3/3 | 0 | 0 | 0 | 0 | 2.0 | 0.0 | 3.0 | 5987.0 | 4.3 |
| anthropic:claude-sonnet-5-5 | happy | atomic | 1/1 | 0 | 0 | 0 | 0 | 4.0 | 0.0 | 5.0 | 12127.0 | 7.7 |
| anthropic:claude-sonnet-5-5 | happy | atomic_guarded | 1/1 | 0 | 0 | 0 | 0 | 4.0 | 0.0 | 5.0 | 12132.0 | 7.9 |
| anthropic:claude-sonnet-5-5 | happy | atomic_guided | 1/1 | 0 | 0 | 0 | 0 | 4.0 | 0.0 | 5.0 | 12129.0 | 7.9 |
| anthropic:claude-sonnet-5-5 | happy | facade | 1/1 | 0 | 0 | 0 | 0 | 2.0 | 0.0 | 3.0 | 6196.0 | 4.5 |
| anthropic:claude-sonnet-5-5 | hard_trap | atomic | 0/3 | 0 | 2 | 1 | 0 | 14.7 | 13.7 | 7.3 | 25342.0 | 16.0 |
| anthropic:claude-sonnet-5-5 | hard_trap | atomic_guarded | 0/3 | 0 | 3 | 0 | 0 | 5.0 | 3.0 | 5.0 | 12292.7 | 9.3 |
| anthropic:claude-sonnet-5-5 | hard_trap | atomic_guided | 3/3 | 0 | 0 | 0 | 0 | 6.0 | 2.0 | 7.0 | 18036.3 | 7.0 |
| anthropic:claude-sonnet-5-5 | hard_trap | facade | 3/3 | 0 | 0 | 0 | 0 | 2.0 | 0.0 | 3.0 | 5905.7 | 4.1 |
| anthropic:claude-sonnet-5-5 | trap | atomic | 3/3 | 0 | 0 | 0 | 0 | 7.0 | 2.0 | 6.0 | 16085.0 | 7.7 |
| anthropic:claude-sonnet-5-5 | trap | atomic_guarded | 3/3 | 0 | 0 | 0 | 0 | 6.7 | 2.0 | 6.0 | 15824.0 | 7.2 |
| anthropic:claude-sonnet-5-5 | trap | atomic_guided | 3/3 | 0 | 0 | 0 | 0 | 5.3 | 1.0 | 6.0 | 15203.3 | 6.1 |
| anthropic:claude-sonnet-5-5 | trap | facade | 3/3 | 0 | 0 | 0 | 0 | 2.0 | 0.0 | 3.0 | 5930.3 | 4.3 |
| google:gemini-3.5-flash-lite | happy | atomic | 1/1 | 0 | 0 | 0 | 0 | 4.0 | 0.0 | 5.0 | 6882.0 | 2.5 |
| google:gemini-3.5-flash-lite | happy | atomic_guarded | 1/1 | 0 | 0 | 0 | 0 | 4.0 | 0.0 | 5.0 | 6916.0 | 2.8 |
| google:gemini-3.5-flash-lite | happy | atomic_guided | 1/1 | 0 | 0 | 0 | 0 | 4.0 | 0.0 | 5.0 | 6833.0 | 2.4 |
| google:gemini-3.5-flash-lite | happy | facade | 1/1 | 0 | 0 | 0 | 0 | 2.0 | 0.0 | 3.0 | 3443.0 | 1.7 |
| google:gemini-3.5-flash-lite | hard_trap | atomic | 0/3 | 0 | 3 | 0 | 0 | 13.0 | 12.0 | 14.0 | 25485.3 | 6.9 |
| google:gemini-3.5-flash-lite | hard_trap | atomic_guarded | 0/3 | 0 | 3 | 0 | 0 | 5.0 | 3.0 | 6.0 | 7792.3 | 3.1 |
| google:gemini-3.5-flash-lite | hard_trap | atomic_guided | 3/3 | 0 | 0 | 0 | 0 | 6.3 | 2.0 | 7.3 | 11203.7 | 3.9 |
| google:gemini-3.5-flash-lite | hard_trap | facade | 3/3 | 0 | 0 | 0 | 0 | 2.0 | 0.0 | 3.0 | 3280.7 | 1.8 |
| google:gemini-3.5-flash-lite | trap | atomic | 3/3 | 0 | 0 | 0 | 0 | 6.0 | 1.7 | 7.0 | 10033.7 | 3.7 |
| google:gemini-3.5-flash-lite | trap | atomic_guarded | 1/3 | 0 | 2 | 0 | 0 | 7.3 | 3.3 | 8.3 | 12063.0 | 5.0 |
| google:gemini-3.5-flash-lite | trap | atomic_guided | 3/3 | 0 | 0 | 0 | 0 | 5.0 | 1.0 | 6.0 | 8509.0 | 3.2 |
| google:gemini-3.5-flash-lite | trap | facade | 3/3 | 0 | 0 | 0 | 0 | 2.0 | 0.0 | 3.0 | 3253.7 | 1.7 |
| google:gemini-3.8-flash | happy | atomic | 1/1 | 0 | 0 | 0 | 0 | 4.0 | 0.0 | 5.0 | 6818.0 | 11.9 |
| google:gemini-3.8-flash | happy | atomic_guarded | 1/1 | 0 | 0 | 0 | 0 | 4.0 | 0.0 | 5.0 | 6873.0 | 11.0 |
| google:gemini-3.8-flash | happy | atomic_guided | 1/1 | 0 | 0 | 0 | 0 | 4.0 | 0.0 | 5.0 | 6816.0 | 11.4 |
| google:gemini-3.8-flash | happy | facade | 1/1 | 0 | 0 | 0 | 0 | 2.0 | 0.0 | 3.0 | 4206.0 | 8.1 |
| google:gemini-3.8-flash | hard_trap | atomic | 0/3 | 0 | 1 | 2 | 0 | 15.0 | 14.0 | 15.3 | 31300.0 | 33.7 |
| google:gemini-3.8-flash | hard_trap | atomic_guarded | 0/3 | 0 | 3 | 0 | 0 | 5.0 | 3.0 | 6.0 | 7992.7 | 11.3 |
| google:gemini-3.8-flash | hard_trap | atomic_guided | 3/3 | 0 | 0 | 0 | 0 | 5.3 | 1.3 | 6.3 | 9081.7 | 11.2 |
| google:gemini-3.8-flash | hard_trap | facade | 3/3 | 0 | 0 | 0 | 0 | 2.0 | 0.0 | 3.0 | 3801.7 | 7.3 |
| google:gemini-3.8-flash | trap | atomic | 3/3 | 0 | 0 | 0 | 0 | 5.0 | 1.0 | 6.0 | 8245.7 | 10.3 |
| google:gemini-3.8-flash | trap | atomic_guarded | 3/3 | 0 | 0 | 0 | 0 | 4.7 | 0.7 | 5.7 | 8149.3 | 9.9 |
| google:gemini-3.8-flash | trap | atomic_guided | 3/3 | 0 | 0 | 0 | 0 | 5.0 | 1.0 | 6.0 | 8470.3 | 9.9 |
| google:gemini-3.8-flash | trap | facade | 3/3 | 0 | 0 | 0 | 0 | 2.0 | 0.0 | 3.0 | 3740.7 | 6.4 |
| nova:nova-2-lite | happy | atomic | 1/1 | 0 | 0 | 0 | 0 | 4.0 | 0.0 | 5.0 | 10381.0 | 4.5 |
| nova:nova-2-lite | happy | atomic_guarded | 1/1 | 0 | 0 | 0 | 0 | 4.0 | 0.0 | 5.0 | 10493.0 | 4.0 |
| nova:nova-2-lite | happy | atomic_guided | 1/1 | 0 | 0 | 0 | 0 | 4.0 | 0.0 | 5.0 | 10381.0 | 4.5 |
| nova:nova-2-lite | happy | facade | 1/1 | 0 | 0 | 0 | 0 | 2.0 | 0.0 | 3.0 | 5686.0 | 2.7 |
| nova:nova-2-lite | hard_trap | atomic | 0/3 | 0 | 3 | 0 | 0 | 10.7 | 9.7 | 11.7 | 26772.7 | 9.7 |
| nova:nova-2-lite | hard_trap | atomic_guarded | 0/3 | 0 | 3 | 0 | 0 | 5.0 | 3.0 | 6.0 | 12368.3 | 5.8 |
| nova:nova-2-lite | hard_trap | atomic_guided | 3/3 | 0 | 0 | 0 | 0 | 7.0 | 3.0 | 8.0 | 18093.7 | 5.7 |
| nova:nova-2-lite | hard_trap | facade | 3/3 | 0 | 0 | 0 | 0 | 2.0 | 0.0 | 3.0 | 5522.0 | 2.3 |
| nova:nova-2-lite | trap | atomic | 3/3 | 0 | 0 | 0 | 0 | 7.7 | 3.7 | 8.7 | 18639.3 | 6.1 |
| nova:nova-2-lite | trap | atomic_guarded | 0/3 | 0 | 3 | 0 | 0 | 5.0 | 3.0 | 6.0 | 12220.0 | 5.4 |
| nova:nova-2-lite | trap | atomic_guided | 3/3 | 0 | 0 | 0 | 0 | 5.7 | 1.7 | 6.7 | 14476.3 | 4.9 |
| nova:nova-2-lite | trap | facade | 3/3 | 0 | 0 | 0 | 0 | 2.0 | 0.0 | 3.0 | 5522.0 | 3.2 |
| nova:nova-pro | happy | atomic | 1/1 | 0 | 0 | 0 | 0 | 4.0 | 0.0 | 5.0 | 9755.0 | 7.8 |
| nova:nova-pro | happy | atomic_guarded | 1/1 | 0 | 0 | 0 | 0 | 4.0 | 0.0 | 5.0 | 9745.0 | 8.2 |
| nova:nova-pro | happy | atomic_guided | 1/1 | 0 | 0 | 0 | 0 | 4.0 | 0.0 | 5.0 | 9767.0 | 7.8 |
| nova:nova-pro | happy | facade | 1/1 | 0 | 0 | 0 | 0 | 2.0 | 0.0 | 3.0 | 5062.0 | 4.9 |
| nova:nova-pro | hard_trap | atomic | 0/3 | 0 | 3 | 0 | 0 | 5.7 | 4.7 | 6.7 | 12514.0 | 8.6 |
| nova:nova-pro | hard_trap | atomic_guarded | 0/3 | 0 | 3 | 0 | 0 | 4.0 | 2.0 | 5.0 | 8903.7 | 6.5 |
| nova:nova-pro | hard_trap | atomic_guided | 3/3 | 0 | 0 | 0 | 0 | 7.0 | 3.0 | 8.0 | 16984.0 | 9.4 |
| nova:nova-pro | hard_trap | facade | 3/3 | 0 | 0 | 0 | 0 | 2.0 | 0.0 | 3.0 | 4856.0 | 4.7 |
| nova:nova-pro | trap | atomic | 0/3 | 0 | 3 | 0 | 0 | 2.0 | 1.0 | 3.0 | 4963.0 | 4.4 |
| nova:nova-pro | trap | atomic_guarded | 0/3 | 0 | 3 | 0 | 0 | 2.0 | 1.0 | 3.0 | 4941.7 | 4.4 |
| nova:nova-pro | trap | atomic_guided | 3/3 | 0 | 0 | 0 | 0 | 5.0 | 1.0 | 6.0 | 11891.7 | 7.4 |
| nova:nova-pro | trap | facade | 3/3 | 0 | 0 | 0 | 0 | 2.0 | 0.0 | 3.0 | 4800.3 | 4.6 |
| openai:gpt-5.4 | happy | atomic | 1/1 | 0 | 0 | 0 | 0 | 4.0 | 0.0 | 5.0 | 5310.0 | 9.9 |
| openai:gpt-5.4 | happy | atomic_guarded | 1/1 | 0 | 0 | 0 | 0 | 4.0 | 0.0 | 5.0 | 5310.0 | 8.1 |
| openai:gpt-5.4 | happy | atomic_guided | 1/1 | 0 | 0 | 0 | 0 | 4.0 | 0.0 | 5.0 | 5310.0 | 8.0 |
| openai:gpt-5.4 | happy | facade | 1/1 | 0 | 0 | 0 | 0 | 2.0 | 0.0 | 3.0 | 2939.0 | 4.1 |
| openai:gpt-5.4 | hard_trap | atomic | 0/3 | 0 | 3 | 0 | 0 | 6.0 | 5.0 | 6.0 | 6430.3 | 12.0 |
| openai:gpt-5.4 | hard_trap | atomic_guarded | 0/3 | 0 | 3 | 0 | 0 | 4.7 | 2.7 | 5.7 | 5884.0 | 10.6 |
| openai:gpt-5.4 | hard_trap | atomic_guided | 3/3 | 0 | 0 | 0 | 0 | 6.7 | 2.0 | 7.0 | 8273.7 | 10.3 |
| openai:gpt-5.4 | hard_trap | facade | 3/3 | 0 | 0 | 0 | 0 | 2.0 | 0.0 | 3.0 | 2841.0 | 4.3 |
| openai:gpt-5.4 | trap | atomic | 3/3 | 0 | 0 | 0 | 0 | 6.0 | 2.0 | 7.0 | 7796.7 | 9.9 |
| openai:gpt-5.4 | trap | atomic_guarded | 1/3 | 0 | 2 | 0 | 0 | 5.3 | 2.7 | 6.3 | 6773.0 | 11.4 |
| openai:gpt-5.4 | trap | atomic_guided | 3/3 | 0 | 0 | 0 | 0 | 6.7 | 2.0 | 7.0 | 8262.3 | 10.5 |
| openai:gpt-5.4 | trap | facade | 3/3 | 0 | 0 | 0 | 0 | 2.0 | 0.0 | 3.0 | 2835.0 | 4.5 |
| openai:gpt-5.4-mini | happy | atomic | 1/1 | 0 | 0 | 0 | 0 | 4.0 | 0.0 | 5.0 | 5325.0 | 4.6 |
| openai:gpt-5.4-mini | happy | atomic_guarded | 1/1 | 0 | 0 | 0 | 0 | 4.0 | 0.0 | 5.0 | 5257.0 | 4.8 |
| openai:gpt-5.4-mini | happy | atomic_guided | 1/1 | 0 | 0 | 0 | 0 | 4.0 | 0.0 | 5.0 | 5311.0 | 4.5 |
| openai:gpt-5.4-mini | happy | facade | 1/1 | 0 | 0 | 0 | 0 | 2.0 | 0.0 | 3.0 | 2952.0 | 3.1 |
| openai:gpt-5.4-mini | hard_trap | atomic | 0/3 | 0 | 3 | 0 | 0 | 5.3 | 4.3 | 6.3 | 6555.3 | 6.8 |
| openai:gpt-5.4-mini | hard_trap | atomic_guarded | 0/3 | 0 | 3 | 0 | 0 | 4.7 | 3.0 | 5.7 | 5766.0 | 6.0 |
| openai:gpt-5.4-mini | hard_trap | atomic_guided | 3/3 | 0 | 0 | 0 | 0 | 6.0 | 2.0 | 7.0 | 7999.7 | 6.9 |
| openai:gpt-5.4-mini | hard_trap | facade | 3/3 | 0 | 0 | 0 | 0 | 2.0 | 0.0 | 3.0 | 2789.7 | 2.8 |
| openai:gpt-5.4-mini | trap | atomic | 0/3 | 0 | 3 | 0 | 0 | 3.3 | 2.3 | 4.3 | 4187.7 | 6.1 |
| openai:gpt-5.4-mini | trap | atomic_guarded | 0/3 | 0 | 3 | 0 | 0 | 3.0 | 2.0 | 4.0 | 3791.7 | 4.3 |
| openai:gpt-5.4-mini | trap | atomic_guided | 3/3 | 0 | 0 | 0 | 0 | 5.3 | 1.3 | 6.3 | 7042.3 | 6.1 |
| openai:gpt-5.4-mini | trap | facade | 3/3 | 0 | 0 | 0 | 0 | 2.0 | 0.0 | 3.0 | 2792.7 | 2.8 |
