# Rajai Mode: write-up

## Short description

Rajai Mode sends a clearly labelled AI notetaker into an online meeting you can't fully attend. You stay under the rajai, the quilt you sleep under. You write rules in plain language, like "Call me if anyone asks for my update." The bot joins Microsoft Teams as "Ayush - AI notetaker", and the host must admit it. It never speaks. It transcribes the meeting with faster-whisper on CPU. Every 15 seconds of meeting time, Amazon Bedrock checks the new speech against your rules. Each alert must quote words that were actually said. When something matters, your phone plays an alarm and an Amazon Polly voice tells you why. You can join with one tap. After the meeting, you get a summary of decisions, deadlines, your tasks and questions for you. On our practice transcript, Nova Pro caught all four key moments with zero false alarms in five runs.

## Inspiration

On cold winter mornings, an early call with a US or EU team can mean getting out of bed for an hour to answer one question. Flu, fog delays or a power cut can make even listening in hard. By the time you read the notes, the team may have moved a deadline or given you a task without hearing from you.

## What it does

Rajai Mode sends an honest AI notetaker into the meeting for you. It listens and wakes you only when one of your rules is met. Each rule has a level: **Call me** (a looping alarm), **Notify me** (a chime) or **Summary only** (no sound). If you leave the rules empty, automatic rules look for questions or requests for you, decisions that affect you, new deadlines and tasks given to you. Every alert shows the reason and a quote from the meeting. When the meeting ends, the app writes a summary.

1. **Set up.** Turn on alerts. Paste the Teams link and enter your name, nicknames and any passcode.
2. **Write your rules.** For example, "Notify me if the client talks about budget." Pick a level for each rule.
3. **Send the bot.** Tap **Join now**. The host admits "Your Name - AI notetaker" from the lobby.
4. **Go back to sleep.** Arm **Bedside mode** and leave the app open with the screen awake. If something matters, the phone rings and a voice explains why.
5. **Join or catch up.** Tap **Join meeting** to open the link, then **I'm in** to dismiss the notetaker. Afterwards, read the summary and the transcript.

## How we built it

Everything runs in the AWS Sydney region (`ap-southeast-2`). It is the only region our account's organization allows.

| Service | Its job |
| --- | --- |
| Amazon Bedrock | Runs the wake checks and writes the summary through the Converse API. Both use Amazon Nova Pro through the `apac.` cross-region inference profile, at temperature 0. |
| Amazon Polly | Turns each alert into speech with the neural voice Kajal (en-IN). The push goes out first, so the voice never delays the alarm. |
| Amazon DynamoDB | Stores meetings, transcript lines, alerts, feedback and push subscriptions in on-demand tables. |
| Amazon S3 | Stores alert audio and optional selfies. The API signs short-lived links. |
| Amazon EC2 | One `m7i-flex.large` (2 vCPU, 8 GiB) runs the Next.js web app, the FastAPI backend, Vexa and its speech-to-text worker. |
| Amazon CloudFront | Gives the web app and the API HTTPS endpoints. |
| AWS CloudFormation | Creates the infrastructure from one template. |
| AWS IAM and Systems Manager | The instance role grants AWS access. Systems Manager gives us a shell and runs deployments without SSH. |

**Meeting bot.** [Vexa](https://github.com/Vexa-ai/vexa) v0.12.28 is an open-source meeting bot. We self-host it on the same EC2 instance. Our backend asks Vexa to send the bot and polls it for finished transcript lines every two seconds.

**Speech-to-text.** Amazon Transcribe is blocked on our account, and our GPU quota is zero. So live meetings use Vexa's own transcription worker, which runs faster-whisper on CPU with the `base.en` model in int8. We made the practice transcript locally with faster-whisper too.

**Platforms.** We tested Microsoft Teams live, and the demo uses Teams. Google Meet blocks the signed-out bot in meetings hosted by personal Gmail accounts. It would need Vexa's authenticated bot mode with a dedicated Google account. We haven't tested Zoom.

**Phone alerts.** The app sends Web Push notifications (VAPID) through a service worker. Bedside mode plays the alarm and the voice message on the phone.

## The wake engine

The hard part is telling "Priya, can you share your update?" apart from "Ayush, can you give us an update on your login page?" Only the second should wake Ayush.

- **Rules in plain language.** You write rules the way you'd say them, and the model applies them. Each check can return up to three alerts, so two moments in the same stretch both fire.
- **Name check.** Every line is checked for your name, your nicknames and names that sound alike. If a name appears with a question or a request, the next AI check runs right away, at most once every five seconds.
- **AI check every 15 seconds.** Every 15 seconds of meeting time, Bedrock reads the new lines with up to 120 seconds of earlier context. In live meetings it also checks after six seconds of silence. The engine runs on the meeting clock, so a replay gives the same checks at any speed.
- **Quote verification.** Every alert must quote the new lines. If the quote isn't found exactly or as a very close match, the alert is rejected. The model can't make up a trigger.
- **Noise control.** The same rule can't fire twice within 90 seconds. A near-duplicate quote can't fire within 120 seconds. A second call within five minutes becomes a notification.
- **Learning from feedback.** You can give each alert a thumbs up or thumbs down. At your next meeting, the check sees up to ten of your recent thumbs-down alerts as examples of what not to wake you for.

**Results.** We replayed a practice meeting transcript with four key moments: a budget cap, a request for Ayush's update, a launch date change and a payment bug given to Ayush. **Nova Pro caught 4/4 moments with zero false alarms in each of five runs** (three with custom rules, two with automatic rules). Nova Lite caught 9/12 with custom rules and 4/8 with automatic rules, also with zero false alarms, so we use Nova Pro. The date change came 32.88 seconds after the update call, so the cooldown turned that second call into a notification in every run. At about 240 checks per hour, we estimate Nova Pro costs around $0.42 per meeting hour.

Two limits apply to these results. The logged runs used 45 seconds of context, while the current engine uses 120 seconds. Replays start from text, so they don't include speech-to-text mistakes such as misheard names.

## Honest by design

- The server always names the bot "<Name> - AI notetaker". The API rejects any other bot name.
- The bot waits in the lobby until the host admits it, and everyone in the meeting sees its name.
- It never speaks, never posts in chat and never acts for you.
- There is no cloned face or voice. Your optional selfie appears only in the app, and the spoken alert plays only on your phone.

## Challenges we ran into

- **No Amazon Transcribe and no GPU.** A service control policy blocks Transcribe, and the GPU quota is zero. We ran Vexa's faster-whisper worker on CPU instead. We timed models on our practice recording. `small.en` took about 4.3 seconds per two-second window and couldn't keep up. `tiny.en` heard "your login page" as "your noggin pitch". `base.en` was the best balance.
- **Names get misheard.** In two short clips where Ayush is spoken to directly, `base.en` wrote "Ayush" correctly only once. `small.en` heard "I wish" and "Aayush". This is why the name check also matches names that sound alike, and why the AI check reads the context, not just the name.
- **No phone calls.** We planned to call the user with Amazon Connect, but our account couldn't enable it. We switched to Web Push with a loud alarm and a Polly voice. A locked phone can only play its normal notification sound, so Bedside mode keeps the app open to ring properly.
- **Google Meet rejected the bot.** Google answered the signed-out bot with "The caller does not have permission", and the join button never appeared. We moved the demo to Teams.
- **Teams rejected the bot's name.** Our first name format used brackets, and Teams doesn't allow them in guest names. The bot couldn't join. Now the name is "<Name> - AI notetaker", and the server strips any character Teams doesn't accept.
- **A small server.** Our account could only launch free-tier instance types. One 2 vCPU, 8 GiB instance runs everything, with a 4 GB swap file and one bot at a time.
- **The wrong person's question.** Early prompts sometimes treated "Priya, can you share your update?" as Ayush's update. The repeated-rule filter then blocked the real moment. We fixed this in the prompt: requests must name the user, and the model must tell answering a question apart from taking on new work.

## What's next

- Turn on scheduled joins. The stack already has an EventBridge Scheduler role and SQS queues, but the app only supports **Join now** today.
- Add sign-in and separate data for each user. The demo uses one shared account with no sign-in.
- Support Google Meet with an authenticated bot account, and test Zoom.

## Links

- Code: https://github.com/goodchanges/rajai-mode
- Demo video: https://youtu.be/mKM54_Ri1ts
