# Codex prompt pack: Rajai Mode

Prompts for building Rajai Mode with Codex, one step at a time, from Thu 17 to Sun 20 December 2026.

| File | Day | Ends with |
| --- | --- | --- |
| [day1.md](day1.md) | Thu 17 Dec | Replay mode catches the scripted moments; desktop push alerts work |
| [day2.md](day2.md) | Fri 18 Dec | A scheduled bot joins a Google Meet on its own and its transcript reaches the wake engine |
| [day3.md](day3.md) | Sat 19 Dec | Full live flow works twice in a row; feature freeze at 10 pm |
| [day4.md](day4.md) | Sun 20 Dec | Video, write-up, submitted by 8 pm IST |

## How to run each prompt

1. Open a terminal in `E:\WinterHacks` and start Codex there (`codex`). Codex reads [`AGENTS.md`](../AGENTS.md) automatically; it holds every decision the prompts rely on.
2. **One prompt per fresh Codex conversation.** Start a new conversation for each numbered prompt. AGENTS.md carries the shared context, and a clean context makes fewer mistakes than one long chat.
3. Do the **You do first** steps by hand before pasting the prompt. Codex can't click in the AWS console, record meetings, or log in for you.
4. Paste everything inside the prompt's code block, nothing else.
5. When Codex finishes, do the **Check** steps yourself. Don't move on until they pass.
6. Commit after every prompt that passes: `git add -A` then `git commit -m "<prompt number>: <what it did>"`. If a later prompt breaks something, you can go back.

## When something fails

Paste this into the same Codex conversation, filling in the brackets:

```text
The check for this step failed.

What I ran:
[exact command]

What happened (full output):
[paste the error or wrong result]

What I expected:
[one line]

Find the root cause before changing code. Explain the cause in two or three sentences, then make the smallest fix, re-run the failing check and the test suite, and show me the output. Do not change unrelated files.
```

If the same thing fails three times, stop, run `git diff` to see what changed, and consider `git checkout -- .` to return to the last commit and retry the prompt in a fresh conversation.

## Honest limits

No set of prompts makes a build mistake-free. These prompts are written so mistakes get caught early: every step has tests or a check you run yourself, each day ends with a go/no-go, and each risky part has a fallback. Read what Codex reports, run the checks, and commit only green steps.

Two facts already decided from Vexa's docs (version 0.12): the bot **can't show a custom photo** in its video tile and **can't post in the meeting chat**. So the bot joins with its labelled name only, `"<Name> (AI notetaker)"`, and your selfie appears on the dashboard and alert page instead.

## Daily money habits

- Stop the EC2 server whenever you're not testing live (prompt 2.1 gives you the command).
- Use transcript replay for prompt tuning; it costs only Bedrock calls.
- Check Billing → Bills once a day.
