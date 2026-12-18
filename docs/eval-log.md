# Practice wake evaluation

Runs use Sydney Bedrock, Nova Lite, the original 300-second call cooldown and the same scoring throughout. Dates are in IST. Each score shows moments caught, then correct levels. Attempts include retries. Token counts come from Converse responses.

| Date | Change | Custom | Auto |
| --- | --- | --- | --- |
| 2026-12-18 | 1. Baseline. Only the update was caught in each run. | 3/12, 3/12 | 2/8, 2/8 |
| 2026-12-19 | 2. Asked for evidence from the newest lines first. Old quotes were still rejected. | 1/4, 1/4 | 1/4, 1/4 |
| 2026-12-19 | 3. Listed eligible new utterances explicitly in the prompt. | 4/4, 3/4 | 1/4, 1/4 |
| 2026-12-19 | 4. Clarified the four default event types in auto mode. Auto caught budget and update. Custom missed the task once. | 11/12, 8/12 | 4/8, 4/8 |
| 2026-12-19 | 5. Included only the active mode’s rules in the system prompt. Auto still repeated the old update. | 4/4, 3/4 | 2/4, 2/4 |
| 2026-12-19 | 6. Expressed the default rules as first-person rules using the custom JSON format. | 10/12, 7/12 | 5/8, 3/8 |

No iteration produced a false alarm or extra. Iterations 1, 4 and 6 used three custom and two auto replays. The other iterations used one of each to diagnose misses. Iterations 4 and 6 tied at 15/20 catches. Iteration 4 had more correct levels (12/20 vs 10/20). I kept iteration 6 for its higher auto coverage and stopped at six.

## Final batch

Each cell gives the alert time in meeting seconds and its assignment method. A dash indicates a miss.

| Run | Budget | Update | Launch change | Task | Levels correct | Calls | Input | Output | Est. USD |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Custom 1 | 85.41 time | 94.91 quote | 127.79 quote | 141.79 quote | 3/4 | 10 | 14,605 | 580 | 0.001066 |
| Custom 2 | — | 94.91 quote | 127.79 quote | 141.79 quote | 2/4 | 10 | 14,432 | 544 | 0.001046 |
| Custom 3 | — | 94.91 quote | 127.79 quote | 141.79 quote | 2/4 | 14 | 14,432 | 546 | 0.001047 |
| Auto 1 | — | 94.91 quote | 127.79 quote | — | 1/4 | 22 | 13,957 | 607 | 0.001032 |
| Auto 2 | 85.41 time | 94.91 quote | 127.79 quote | — | 2/4 | 22 | 14,142 | 609 | 0.001044 |

Both commands exited 1. The budget alerts quoted the follow-up about spending approval, 15 seconds after the budget line ended. The launch alert was a notification 32.88 seconds after the update call, inside the call cooldown. Priya and Ayushman stayed clear.

Across all six iterations, 21 replays made 301 Converse attempts with 298,487 input and 11,564 output tokens. Estimated cost was $0.021719 using approximate [Nova Lite APAC prices](https://dvarahq.com/models/bedrock/apac-amazon-nova-lite-v1-0). Check [Bedrock pricing](https://aws.amazon.com/bedrock/pricing/) for current rates.
