"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { platformFor, platforms } from "../../../meeting";
import { Icon, SelfieCard } from "../../../ui";
import { Feedback, JoinActions, type Verdict } from "./alert-actions";
import VoicePlayer from "./voice-player";

type MeetingAlert = {
  meeting_id: string;
  level: "call" | "notify" | "summary";
  reason: string;
  quote: string;
  at_s: number;
  created_at: string;
  meeting_url: string | null;
  audio_url: string | null;
  display_name: string;
  selfie_url?: string | null;
  feedback: Verdict | null;
};

function meetingTime(seconds: number) {
  const total = Math.floor(seconds);
  const hours = Math.floor(total / 3600);
  const minutes = String(Math.floor(total / 60) % 60).padStart(2, "0");
  const rest = String(total % 60).padStart(2, "0");
  return `${hours ? hours + ":" : ""}${minutes}:${rest}`;
}

export default function AlertView({ path, meetingPath }: { path: string; meetingPath: string }) {
  const [alert, setAlert] = useState<MeetingAlert | null>(null);
  const [error, setError] = useState("");
  const [audioTimedOut, setAudioTimedOut] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const player = useRef<{ stop: () => void }>(null);

  useEffect(() => {
    const controller = new AbortController();
    const timer = window.setTimeout(() => controller.abort(), 15000);
    let active = true;
    async function load() {
      try {
        const response = await fetch(path, { signal: controller.signal, cache: "no-store" });
        if (!active) return;
        if (response.status === 404) {
          setError("This alert couldn’t be found.");
          return;
        }
        if (!response.ok) throw new Error();
        const data: MeetingAlert = await response.json();
        if (active) setAlert(data);
      } catch {
        if (active) setError("Couldn’t load the alert. Check your connection and try again.");
      } finally {
        window.clearTimeout(timer);
      }
    }
    void load();
    return () => {
      active = false;
      controller.abort();
    };
  }, [path, attempt]);

  // Summary-only alerts have no push or voice delivery.
  const preparingAudio = alert && alert.level !== "summary" && !alert.audio_url && !audioTimedOut;

  useEffect(() => {
    if (!preparingAudio) return;

    const controller = new AbortController();
    const { signal } = controller;
    let pending = false;
    const timeout = window.setTimeout(() => {
      controller.abort();
      setAudioTimedOut(true);
    }, 30000);
    const timer = window.setInterval(async () => {
      if (pending || signal.aborted) return;
      pending = true;
      try {
        const response = await fetch(path, { signal, cache: "no-store" });
        if (!response.ok) return;
        const { audio_url }: MeetingAlert = await response.json();
        if (audio_url && !signal.aborted) {
          setAlert((current) => current && { ...current, audio_url });
        }
      } catch {
        // Keep the alert usable and retry transient failures on the next tick.
      } finally {
        pending = false;
      }
    }, 2000);

    return () => {
      window.clearInterval(timer);
      window.clearTimeout(timeout);
      controller.abort();
    };
  }, [path, preparingAudio]);

  if (error) {
    return (
      <div className="space-y-6 p-8 text-center">
        <p role="alert">{error}</p>
        <button className="action primary" onClick={() => { setError(""); setAttempt((n) => n + 1); }}>
          Retry
        </button>
      </div>
    );
  }
  if (!alert) return <p role="status" className="p-8 text-center text-muted">Loading alert…</p>;

  const urgent = alert.level === "call";
  const platform = platformFor(alert.meeting_url ?? "");
  const source = platform ? platforms[platform] : alert.meeting_url ? "your meeting" : "a replay";
  const time = new Date(alert.created_at).toLocaleTimeString([], {
    hour: "numeric", minute: "2-digit",
  });

  return (
    <article className="p-5 pt-3 sm:p-7 sm:pt-5">
      <div className="flex items-center justify-between gap-2 text-sm font-medium">
        <span className={`flex items-center gap-2 ${urgent ? "text-danger" : "text-accent"}`}>
          <Icon name={urgent ? "phone" : "bell"} size={17} />
          {urgent ? "Urgent alert" : "Meeting alert"}
        </span>
        <Link className="flex min-h-11 items-center gap-1 text-muted hover:text-ink"
          href={"/meetings/" + encodeURIComponent(alert.meeting_id)}>
          View meeting <Icon name="right" size={16} />
        </Link>
      </div>
      <h1 className="mt-2 font-serif text-[2.25rem] leading-tight sm:text-[2.5rem]">You&apos;re needed</h1>
      <p className="note mt-1">
        Alert from your AI notetaker in {source}, <time dateTime={alert.created_at}>{time}</time>
      </p>
      <p className="mt-4 text-lg leading-snug font-medium wrap-anywhere">{alert.reason}</p>
      <figure className={"mt-4 mb-5 rounded-r-xl border-l-[3px] bg-wash px-4 py-3 " + (urgent ? "border-madder" : "border-indigo")}>
        <blockquote className="font-serif leading-relaxed wrap-anywhere">“{alert.quote}”</blockquote>
        <figcaption className="mt-2 text-sm text-muted">
          {meetingTime(alert.at_s)} into the meeting
        </figcaption>
      </figure>
      <div className="grid gap-3">
        {alert.meeting_url && platform && (
          <JoinActions url={alert.meeting_url} meetingPath={meetingPath} stopAudio={() => player.current?.stop()} />
        )}
        {alert.level !== "summary" && (
          <VoicePlayer ref={player} url={alert.audio_url} urgent={urgent}
            reason={alert.reason} quote={alert.quote} />
        )}
        {!alert.audio_url && (
          <p role="status" className="note text-center">
            {preparingAudio ? "Preparing voice message…" : "Voice message unavailable."}
          </p>
        )}
      </div>
      <Feedback path={path} saved={alert.feedback} />
      {alert.selfie_url && (
        <div className="mt-5"><SelfieCard name={alert.display_name} url={alert.selfie_url} /></div>
      )}
    </article>
  );
}
