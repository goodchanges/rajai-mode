import { useState } from "react";
import { Icon } from "../../../ui";

export type Verdict = "up" | "down";

type JoinProps = {
  url: string;
  meetingPath: string;
  stopAudio: () => void;
};

export function JoinActions({ url, meetingPath, stopAudio }: JoinProps) {
  const [asked, setAsked] = useState(false);
  const [state, setState] = useState<"ready" | "leaving" | "left" | "error">("ready");

  async function confirmJoined() {
    if (state === "leaving" || state === "left") return;
    stopAudio();
    setState("leaving");
    try {
      // The bot leaves and finishes its final AI check before the API responds.
      const response = await fetch(meetingPath + "/im-in", {
        method: "POST", signal: AbortSignal.timeout?.(60000),
      });
      if (!response.ok || (await response.json()).status !== "ended") throw new Error();
      setState("left");
    } catch {
      setState("error");
    }
  }

  return (
    <>
      <a className="action primary" href={url} target="_blank" rel="noopener noreferrer"
        onClick={() => { stopAudio(); setAsked(true); }}>
        Join meeting
        <span className="-rotate-45"><Icon name="arrow" /></span>
      </a>
      {state === "left" ? (
        <p role="status" className="flex items-center justify-center gap-2 py-2 text-center text-sm font-medium text-emerald-200">
          <Icon name="check" size={18} />Your notetaker has left. Good luck!
        </p>
      ) : (
        <div className="space-y-2">
          {asked && <p role="status" className="text-center font-medium">Did you join?</p>}
          <button type="button" className="action secondary disabled:opacity-60"
            onClick={confirmJoined} disabled={state === "leaving"}>
            <Icon name="check" />
            {state === "leaving" ? "Finishing up…" : asked ? "Yes, I'm in" : "I'm in"}
          </button>
          {state === "error" && (
            <p role="alert" className="issue text-center">Couldn’t confirm that your notetaker left. Please try again.</p>
          )}
        </div>
      )}
    </>
  );
}

export function Feedback({ path, saved }: { path: string; saved: Verdict | null }) {
  const [verdict, setVerdict] = useState(saved);
  const [pending, setPending] = useState<Verdict | null>(null);
  const [error, setError] = useState(false);

  async function submit(vote: Verdict) {
    if (pending || verdict) return;
    setPending(vote);
    setError(false);
    try {
      const response = await fetch(path + "/feedback", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ verdict: vote }),
        signal: AbortSignal.timeout?.(15000),
      });
      if (!response.ok) throw new Error();
      setVerdict(vote);
    } catch {
      setError(true);
    } finally {
      setPending(null);
    }
  }

  return (
    <section className="mt-5 border-t border-white/10 pt-5" aria-label="Alert feedback">
      <div className="flex items-center justify-between gap-3">
        <p role="status" className="text-[0.95rem] font-medium leading-snug">
          {verdict ? "Thanks, I'll learn from this." : pending ? "Saving…" : "Was this worth waking you?"}
        </p>
        <div className="flex shrink-0 gap-2">
          {(["up", "down"] as const).map((vote) => (
            <button key={vote} type="button" aria-label={"Thumbs " + vote}
              aria-pressed={verdict === vote} disabled={!!verdict || !!pending}
              onClick={() => submit(vote)}
              className={"grid size-12 place-items-center rounded-xl border text-xl transition-colors enabled:cursor-pointer enabled:hover:border-accent " +
                ((verdict ?? pending) === vote ? "border-accent bg-accent/20" : "border-white/15 bg-white/5 disabled:opacity-40")}>
              {vote === "up" ? "👍" : "👎"}
            </button>
          ))}
        </div>
      </div>
      {error && <p className="issue" role="alert">Couldn’t save your feedback. Please try again.</p>}
    </section>
  );
}
