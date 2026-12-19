"use client";

import Link from "next/link";
import { useState } from "react";
import { type Meeting, platformFor, platforms, StatusChip } from "../../meeting";
import { Icon, SelfieCard } from "../../ui";
import { Alerts, FullTranscript, Transcript } from "./activity";
import Bedside from "./bedside";
import MeetingSummary from "./summary";
import type { Session } from "./use-bedside-alerts";
import { useMeeting } from "./use-meeting";

type Action = "im-in" | "stop" | "start" | "summary";

function Header({ meeting }: { meeting: Meeting }) {
  const platform = meeting.platform ?? platformFor(meeting.meeting_url ?? "");
  const date = meeting.start_at ?? meeting.created_at;
  const replay = meeting.source_kind !== "live";
  const title = (platform && platforms[platform]) || meeting.replay_name || "Meeting";
  return (
    <div className="min-w-0 grow">
      <div className="flex flex-wrap items-center gap-2.5">
        <h1 className="mr-1 text-3xl font-semibold tracking-tight wrap-anywhere sm:text-4xl">
          {title[0].toUpperCase() + title.slice(1)}
        </h1>
        <StatusChip meeting={meeting} />
        {replay && (
          <span className="inline-flex items-center gap-1.5 rounded-full border border-accent/35 px-2.5 py-1 text-[13px] font-semibold text-accent">
            <Icon name="replay" size={15} />Replay
          </span>
        )}
      </div>
      <div className="mt-3 flex flex-wrap gap-x-5 gap-y-2 text-sm text-muted">
        <time className="flex items-center gap-2" dateTime={date}>
          <Icon name="clock" size={16} />
          {new Date(date).toLocaleString(undefined, {
            month: "short", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit",
          })}
        </time>
        <span className="flex min-w-0 items-center gap-2 wrap-anywhere">
          <Icon name="person" size={16} />{meeting.bot_name}
        </span>
      </div>
    </div>
  );
}

function failureReason(error: string | null) {
  if (!error || error === "The Vexa bot failed.") return "Your notetaker couldn’t join this meeting.";
  if (error.startsWith("Could not reach Vexa")) return "We couldn’t reach the notetaker service.";
  if (error.startsWith("Vexa timed out")) return "The notetaker service took too long to respond.";
  if (error.startsWith("Vexa request failed")) return "The notetaker service couldn’t complete the join request.";
  return error.replace(/^Vexa\b/, "The notetaker service");
}

export default function MeetingView({ id }: { id: string }) {
  const path = "/api/backend/meetings/" + encodeURIComponent(id);
  const [session, setSession] = useState<Session | null>(null);
  const { meeting, lines, alerts, reconnecting, missing, refresh } = useMeeting(path, !!session);
  const [busy, setBusy] = useState<Action | null>(null);
  const [error, setError] = useState("");

  async function act(action: Action) {
    if (busy) return;
    if (action === "stop" && !window.confirm("Stop the notetaker and finish this meeting?")) return;
    if (action === "im-in" && !window.confirm("You’re in the meeting. Have the notetaker leave and write your summary?")) return;
    setBusy(action);
    setError("");
    try {
      const response = await fetch(path + "/" + action, { method: "POST" });
      if (!response.ok) {
        const result = await response.json();
        setError(typeof result.detail === "string" ? result.detail : "That didn’t work. Please try again.");
      }
    } catch {
      setError("Couldn’t confirm that request. Check your connection and try again.");
    } finally {
      // A failed start or summary can also change the error saved on the meeting.
      refresh();
      setBusy(null);
    }
  }

  if (missing) {
    return (
      <section className="panel">
        <h1 className="section-title">Meeting not found</h1>
        <Link href="/" className="btn secondary mt-4">Back to dashboard</Link>
      </section>
    );
  }

  const connection = reconnecting && (
    <p role="status" className="mb-4 rounded-xl border border-amber-200/20 bg-amber-200/10 px-4 py-2 text-sm text-amber-200">
      Reconnecting…
    </p>
  );
  if (!meeting) return connection || <p role="status" className="note">Loading meeting…</p>;

  const { status, bot_name, summary, summary_error } = meeting;
  const live = status === "live";
  const ended = status === "ended";

  return (
    <>
      {connection}
      <header className="mb-6 flex flex-col gap-5 md:flex-row md:flex-wrap md:items-center">
        <Header meeting={meeting} />
        <Bedside meeting={meeting} path={path} alerts={alerts}
          reconnecting={reconnecting} session={session} setSession={setSession} />
        {meeting.selfie_url && (
          <div className="w-full max-w-56 shrink-0">
            <SelfieCard name={meeting.display_name} url={meeting.selfie_url} />
          </div>
        )}
        {(live || status === "joining") && (
          <div className="flex shrink-0 flex-wrap gap-3">
            {live && meeting.source_kind === "live" && (
              <button className="btn primary grow" disabled={!!busy} onClick={() => act("im-in")}>
                <Icon name="check" />{busy === "im-in" ? "Finishing…" : "I'm in"}
              </button>
            )}
            <button className="btn secondary grow" disabled={!!busy} onClick={() => act("stop")}>
              <span aria-hidden className="size-2.5 rounded-xs bg-rose-300" />
              {busy === "stop" ? "Stopping…" : "Stop notetaker"}
            </button>
          </div>
        )}
      </header>
      {error && error !== meeting.error && error !== summary_error && (
        <p role="alert" className="mb-4 text-rose-200">{error}</p>
      )}
      {status === "joining" && (
        <div className="panel flex items-center gap-4" role="status">
          <span aria-hidden className="size-5 shrink-0 rounded-full border-2 border-accent/30 border-t-accent motion-safe:animate-spin" />
          <p className="wrap-anywhere">{meeting.vexa_status === "awaiting_admission"
            ? "Waiting for the host to let '" + bot_name + "' in." : "Your notetaker is joining…"}</p>
        </div>
      )}
      {status === "failed" && (
        <section className="panel space-y-4">
          <p role="alert" className="wrap-anywhere text-rose-200">{failureReason(meeting.error)}</p>
          <button className="btn primary" disabled={!!busy} onClick={() => act("start")}>
            {busy === "start" ? "Trying again…" : "Try again"}
          </button>
        </section>
      )}
      {(live || ended) && (
        <div className={"grid items-start gap-5 md:grid-cols-[minmax(0,1.55fr)_minmax(19rem,1fr)] " +
          (meeting.selfie_url ? "[--panel-offset:23.5rem]" : "[--panel-offset:20.25rem]")}>
          {live ? <Transcript lines={lines} /> : (
            <div className="min-w-0 space-y-5">
              {meeting.error && <p className="issue">{meeting.error}</p>}
              {summary_error && (
                <section className="panel space-y-4">
                  <p role="alert">Your transcript is saved. We couldn’t generate the summary.</p>
                  <button className="btn primary" disabled={!!busy} onClick={() => act("summary")}>
                    <Icon name="spark" />{busy === "summary" ? "Regenerating…" : "Regenerate summary"}
                  </button>
                </section>
              )}
              {summary && <MeetingSummary summary={summary} />}
              {!summary && !summary_error && <p className="panel text-muted">No summary is available for this meeting.</p>}
              <FullTranscript lines={lines} />
            </div>
          )}
          <Alerts id={id} alerts={alerts} live={live} />
        </div>
      )}
    </>
  );
}
