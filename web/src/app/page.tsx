"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { type Meeting, MeetingTitle, StatusChip } from "./meeting";
import { Icon, SelfieCard } from "./ui";

type Row = Meeting & { alert_count: number };

export default function Dashboard() {
  const [rows, setRows] = useState<Row[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function load() {
      try {
        const response = await fetch("/api/backend/meetings", {
          signal: controller.signal, cache: "no-store",
        });
        if (!response.ok) throw new Error();
        const meetings: Row[] = await response.json();
        if (controller.signal.aborted) return;
        setRows(meetings.sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at)));
        setFailed(false);
        if (meetings.some((m) => m.status === "live" || m.status === "joining")) {
          timer = setTimeout(load, 10000);
        }
      } catch {
        if (!controller.signal.aborted) setFailed(true);
      }
    }
    void load();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [retry]);

  const empty = rows?.length === 0;
  return (
    <>
      <section className="landscape flex min-h-[300px] flex-col items-start justify-end gap-5 overflow-hidden rounded-3xl border border-white/10 p-6 pt-44 sm:min-h-[250px] sm:justify-center sm:px-12 sm:py-10">
        <div>
          <h1 className="heading">{empty ? "No meetings yet" : "Your meetings"}</h1>
          <p className="mt-2 max-w-[23rem] text-pretty leading-relaxed text-[#d0d6ef]">
            {empty ? "Send an AI notetaker to listen in and wake you when you’re needed."
              : "Follow live meetings and catch up on what you missed."}
          </p>
        </div>
        <Link href="/new" className="btn primary">
          <Icon name="plus" /> {empty ? "Schedule your first meeting" : "New meeting"}
        </Link>
      </section>
      {failed && (
        <div role="alert" className="panel mt-6 flex flex-wrap items-center justify-between gap-3">
          Couldn’t load your meetings.
          <button className="btn secondary" onClick={() => setRetry(retry + 1)}>Try again</button>
        </div>
      )}
      {!rows && !failed && <p className="mt-8 text-muted" role="status">Loading meetings…</p>}
      {rows && !empty && (
        <section className="mt-8">
          <h2 className="mb-4 flex items-center gap-2.5 text-lg font-semibold">
            All meetings <span className="text-sm font-medium text-muted">({rows.length})</span>
          </h2>
          <ul className="grid gap-3">
            {rows.map((meeting) => (
              <li key={meeting.meeting_id}>
                <Link href={"/meetings/" + encodeURIComponent(meeting.meeting_id)}
                  className="group grid items-center gap-4 rounded-[20px] border border-white/10 bg-panel p-5 transition-colors hover:border-accent/50 hover:bg-[#1a2240] lg:grid-cols-[1fr_auto] lg:px-6">
                  <div className="flex min-w-0 flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
                    <MeetingTitle meeting={meeting} />
                    {meeting.selfie_url && (
                      <div className="w-full max-w-72 sm:w-60">
                        <SelfieCard name={meeting.display_name} url={meeting.selfie_url} />
                      </div>
                    )}
                  </div>
                  <div className="flex flex-wrap items-center gap-x-3 gap-y-2 lg:w-96 lg:gap-6">
                    <StatusChip meeting={meeting} />
                    <span className="ml-auto flex items-center gap-1.5 text-sm whitespace-nowrap text-muted">
                      <Icon name="bell" size={17} />
                      {meeting.alert_count} {meeting.alert_count === 1 ? "alert" : "alerts"}
                    </span>
                    <span className="text-muted group-hover:text-accent"><Icon name="right" size={18} /></span>
                  </div>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  );
}
