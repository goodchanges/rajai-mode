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

## Multiple decisions per check · 2026-12-19

These replays score the model’s raw level before rule enforcement or cooldown. An alert can cover one moment. Quotes get priority over time matches. All runs kept the same fixtures, 45-second window and noise settings. Both models used temperature 0 and a 2,048-token output limit.

### Before further tuning

The [baseline report](eval-multi-baseline.txt) prints the exact window, raw tool input and gate action at each miss. Each missed decision had valid evidence. None of its quotes reached the 90-point duplicate threshold against a preceding alert. The 90-second repeated-rule filter explains all ten suppressions.

| Model and run | Moment | Explanation |
| --- | --- | --- |
| Lite custom 2 | Update | The microphone check had already triggered the update rule 77.91 seconds earlier. |
| Lite auto 1 | Task | The task rule had already fired within 90 seconds. The gate suppressed the valid payment request and validation rejected two old quotes. |
| Pro custom 1 | Update | The question to Priya triggered the update rule 58.91 seconds before Ayush’s turn. |
| Pro custom 1 | Task | The dashboard request used the assignment rule 56.38 seconds before the actual assignment. |
| Pro custom 2 | Update | The earlier request to Priya blocked Ayush’s update under the same rule. |
| Pro custom 2 | Task | The earlier dashboard request blocked the payment assignment under the same rule. |
| Pro custom 3 | Update | The prior alert for Priya’s update suppressed Ayush’s update. |
| Pro custom 3 | Task | The dashboard alert suppressed the valid first item. The model also exceeded the three-item limit. |
| Pro auto 1 | Task | An earlier alert used the assignment rule within 90 seconds, suppressing the payment request. |
| Pro auto 2 | Task | The model returned the correct task again, but the assignment rule was still inside the repeat window. |

### Baseline comparison

| Model | Mode | Caught | Correct levels | False alarms | Extras | Cooldown downgrades | USD/run | USD/hour |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Lite | custom | 11/12 | 11/12 | 3 | 1 | 3 | 0.001351 | 0.032413 |
| Lite | auto | 7/8 | 6/8 | 0 | 1 | 1 | 0.001449 | 0.034768 |
| Pro | custom | 6/12 | 6/12 | 3 | 3 | 3 | 0.016794 | 0.403059 |
| Pro | auto | 6/8 | 4/8 | 0 | 0 | 0 | 0.016937 | 0.406486 |

### Prompt changes on 2026-12-19

1. [Require a named recipient for personal requests](eval-multi-1.txt). Lite custom cleared the false alarms but counted the dashboard preference as a task in all three runs. Lite caught 9/12 custom and 7/8 auto, with 0 and 2 false alarms. Pro caught 6/12 custom and 5/8 auto, with 3 and 0 false alarms. Neither passed.

2. Added evidence from the existing name matcher for the new lines in each window. [Lite](eval-multi-2-lite.txt) caught 9/12 custom and 4/8 auto. It returned `wake=false` on all three custom budget checks. [Pro](eval-multi-2-pro.txt) caught 12/12 custom and 7/8 auto. It treated a request for an update as an assignment in auto mode. The repeated-rule filter then suppressed the real task in run 2.
3. Clarified how to distinguish answering a question now from taking ownership of new work. This changed only auto checks with a name match. [Lite](eval-multi-3-lite.txt) caught 4/8 and missed both deadlines. [Pro](eval-multi-3-pro.txt) caught 8/8 with all levels correct. The custom prompts were unchanged, so the three custom runs per model from change 2 still apply.

### Final comparison on the practice fixture

| Model | Mode | Caught | Correct levels before NoiseGate | False alarms | Extras | Cooldown downgrades | USD/run | USD/hour |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Lite | custom | 9/12 | 9/12 | 0 | 0 | 3 | 0.001291 | 0.030995 |
| Lite | auto | 4/8 | 4/8 | 0 | 0 | 0 | 0.001346 | 0.032313 |
| Pro | custom | 12/12 | 12/12 | 0 | 0 | 3 | 0.017728 | 0.425484 |
| Pro | auto | 8/8 | 8/8 | 0 | 0 | 2 | 0.017523 | 0.420558 |

**Nova Pro was the only model to pass.** It caught all four moments by quote on every run, including the optional auto budget moment. The deadline followed the update call by 32.88 seconds, so NoiseGate downgraded it to a notification in all five runs. Lite received one auto budget credit by time alone for an unrelated code review quote under the existing assignment rule.

Costs use measured Converse input and output tokens and 240 checks per hour. Approximate Sydney rates per million input and output tokens are $0.063 and $0.252 for [Lite](https://instances.usage.ai/ai/nova-lite), and $0.84 and $3.36 for [Pro](https://modeleol.com/models/amazon-nova-pro). Check [Bedrock pricing](https://aws.amazon.com/bedrock/pricing/) for current rates. Across this baseline and three changes, 34 replays made 340 checks and 398 Converse attempts, using 537,410 input and 45,390 output tokens for an estimated $0.317179.
