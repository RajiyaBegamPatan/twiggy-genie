Run on 26 Dec 2026 against https://twiggy-genie-gamma-orpin.vercel.app, 40 intents.

| Measure | Result |
|---|---|
| Task success | 38 of 40 (95%) |
| Constraint violations | 0 |
| Average tool calls per task | 3.5 |
| Time per AI reply | median 2.2 s, slowest 15.0 s |
| Average cost per task at paid prices | $0.0031 |
| Models that answered | gemini:gemini-3.5-flash-lite (30 tasks), gemini:gemini-3.1-flash-lite (13 tasks), groq:openai/gpt-oss-120b (3 tasks) |
| Our own multi-turn and override tests (not counted above) | 4 of 4 |

Failures:

- Intent 15 "chicken biryani for two": ordered something else: Chicken Kathi Roll (Combo)
- Intent 29 "chicken biryani for two": ordered something else: Butter Chicken (Special)
