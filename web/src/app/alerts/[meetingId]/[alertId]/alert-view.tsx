"use client";

import { useEffect, useState } from "react";
import VoicePlayer from "./voice-player";
import { SelfieCard } from "../../../ui";

type MeetingAlert = {
  level: "call" | "notify" | "summary";
  reason: string;
  quote: string;
  at_s: number;
  created_at: string;
  meeting_url: string | null;
  audio_url: string | null;
  display_name: string;
  selfie_url?: string | null;
};

function meetingTime(seconds: number) {
  const total = Math.floor(seconds);
  const hours = Math.floor(total / 3600);
  const minutes = String(Math.floor(total / 60) % 60).padStart(2, "0");
  const rest = String(total % 60).padStart(2, "0");
  return `${hours ? hours + ":" : ""}${minutes}:${rest}`;
}

export default function AlertView({ path }: { path: string }) {
  const [alert, setAlert] = useState<MeetingAlert | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      try {
        const response = await fetch(path, { signal: controller.signal, cache: "no-store" });
        if (response.status === 404) {
          setError("This alert couldn’t be found.");
          return;
        }
        if (!response.ok) throw new Error("Alert unavailable");
        setAlert(await response.json());
      } catch {
        if (!controller.signal.aborted) setError("Couldn’t load the alert. Please try again.");
      }
    }
    void load();
    return () => controller.abort();
  }, [path]);

  if (error) {
    return (
      <div className="space-y-6 p-8 text-center">
        <p role="alert">{error}</p>
        <button className="action primary" onClick={() => window.location.reload()}>Retry</button>
      </div>
    );
  }
  if (!alert) return <p role="status" className="p-8 text-center text-muted">Loading alert…</p>;

  const urgent = alert.level === "call";
  const time = new Date(alert.created_at).toLocaleTimeString([], {
    hour: "numeric", minute: "2-digit",
  });

  return (
    <article className="p-6 sm:p-9">
      <div className="flex items-center justify-between gap-2 text-sm font-medium">
        <span className={`flex items-center gap-2 ${urgent ? "text-amber-200" : "text-accent"}`}>
          <span aria-hidden="true" className="size-2 rounded-full bg-current" />
          {urgent ? "Urgent alert" : "Meeting alert"}
        </span>
        <time dateTime={alert.created_at} className="text-muted">{time}</time>
      </div>
      {alert.selfie_url && (
        <div className="mt-5"><SelfieCard name={alert.display_name} url={alert.selfie_url} /></div>
      )}
      <h1 className="mt-5 text-4xl font-semibold tracking-tight sm:text-[42px]">You&apos;re needed</h1>
      <p className="mt-3 text-lg leading-relaxed wrap-anywhere">{alert.reason}</p>
      <figure className="my-6 rounded-r-2xl border-l-[3px] border-accent bg-white/5 p-5">
        <blockquote className="leading-relaxed wrap-anywhere">“{alert.quote}”</blockquote>
        <figcaption className="mt-3 text-sm text-muted">
          {meetingTime(alert.at_s)} into the meeting
        </figcaption>
      </figure>
      <div className="grid gap-3">
        {alert.meeting_url && /^https:\/\//i.test(alert.meeting_url) && (
          <a className="action primary" href={alert.meeting_url} target="_blank" rel="noopener noreferrer">
            Join meeting
            <svg aria-hidden="true" width="20" height="20" viewBox="0 0 20 20" fill="none"
              stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M4 16 16 4M5 4h11v11" />
            </svg>
          </a>
        )}
        {alert.audio_url ? (
          <VoicePlayer url={alert.audio_url} urgent={urgent} />
        ) : (
          <p className="text-center text-muted">Voice message unavailable.</p>
        )}
        {/* TODO(day 3): “I'm in” and thumbs feedback buttons. */}
      </div>
    </article>
  );
}
