"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { type Meeting, MeetingTitle, StatusChip } from "../../meeting";
import { SelfieCard } from "../../ui";

export default function MeetingView({ id }: { id: string }) {
  const path = "/api/backend/meetings/" + encodeURIComponent(id);
  const [meeting, setMeeting] = useState<Meeting | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [refresh, setRefresh] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function load() {
      try {
        const response = await fetch(path, { signal: controller.signal, cache: "no-store" });
        if (!response.ok) throw new Error();
        const current: Meeting = await response.json();
        if (controller.signal.aborted) return;
        setMeeting(current);
        if (["joining", "live"].includes(current.status)) timer = setTimeout(load, 3000);
      } catch {
        if (!controller.signal.aborted) setError("Couldn’t load the meeting. Refresh to try again.");
      }
    }
    void load();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [path, refresh]);

  async function stop() {
    if (!window.confirm("Stop the notetaker and finish this meeting?")) return;
    setBusy(true);
    setError("");
    try {
      const response = await fetch(path + "/stop", { method: "POST" });
      if (!response.ok) throw new Error();
      setRefresh((n) => n + 1);
    } catch {
      setError("Couldn’t confirm the stop. Check the meeting and try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto max-w-xl">
      <Link href="/" className="mb-4 inline-flex min-h-11 items-center text-accent">← Dashboard</Link>
      <article className="panel space-y-5" aria-live="polite">
        {!meeting && !error && <p>Loading meeting…</p>}
        {meeting && (
          <>
            <div className="flex flex-wrap items-center justify-between gap-4">
              <MeetingTitle meeting={meeting} />
              <StatusChip meeting={meeting} />
            </div>
            {meeting.selfie_url && <SelfieCard name={meeting.display_name} url={meeting.selfie_url} />}
            <p className="wrap-anywhere text-muted">{meeting.bot_name}</p>
            {meeting.status === "joining" && (
              <p>{meeting.vexa_status === "awaiting_admission"
                ? "Waiting for the host to admit your notetaker." : "Your notetaker is joining…"}</p>
            )}
            {meeting.error && <p role="alert" className="text-rose-200">{meeting.error}</p>}
            {meeting.status === "ended" && meeting.summary && <p>{meeting.summary.tldr}</p>}
            {["joining", "live"].includes(meeting.status) && (
              <button className="btn secondary w-full" disabled={busy} onClick={stop}>
                {busy ? "Stopping…" : "Stop notetaker"}
              </button>
            )}
          </>
        )}
        {error && (
          <div role="alert">
            <p className="mb-3 text-rose-200">{error}</p>
            <button className="btn secondary" onClick={() => { setError(""); setRefresh(refresh + 1); }}>
              Refresh
            </button>
          </div>
        )}
      </article>
    </div>
  );
}
