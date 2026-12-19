"use client";

import Link from "next/link";
import { useEffect, useState, type CSSProperties } from "react";
import { Quilt, RiseText } from "./art";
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
      <section className="grid items-center gap-2 overflow-hidden rounded-[20px] bg-cotton px-6 pt-8 pb-2 sm:px-10 md:grid-cols-[1.05fr_1fr] md:gap-6 md:py-10">
        <div className="relative z-10">
          <h1 className="font-serif text-[2.6rem] leading-[1.05] tracking-[-0.015em] text-ink sm:text-[3.25rem]">
            <RiseText text={empty ? "Stay under the rajai." : "Your meetings"} />
          </h1>
          <p className="rise mt-4 max-w-[26rem] text-pretty text-[1.05rem] leading-relaxed text-muted" style={{ "--i": 4 } as CSSProperties}>
            {empty ? "Send an honest AI notetaker to your call. It listens, and wakes you only when you’re needed."
              : "Follow live meetings and catch up on what you missed."}
          </p>
          <Link href="/new" className="rise btn primary mt-6" style={{ "--i": 5 } as CSSProperties}>
            <Icon name="plus" /> {empty ? "Send your first notetaker" : "New meeting"}
          </Link>
        </div>
        <Quilt className="-mx-4 mt-2 md:mx-0 md:mt-0" />
      </section>
      {failed && (
        <div role="alert" className="panel mt-6 flex flex-wrap items-center justify-between gap-3">
          Couldn’t load your meetings.
          <button className="btn secondary" onClick={() => setRetry(retry + 1)}>Try again</button>
        </div>
      )}
      {!rows && !failed && <p className="mt-8 text-muted" role="status">Loading meetings…</p>}
      {rows && !empty && (
        <section className="mt-10">
          <h2 className="mb-4 flex items-baseline gap-2.5 font-serif text-2xl">
            All meetings <span className="font-sans text-sm font-medium text-muted">{rows.length}</span>
          </h2>
          <ul className="grid gap-3">
            {rows.map((meeting) => (
              <li key={meeting.meeting_id}>
                <Link href={"/meetings/" + encodeURIComponent(meeting.meeting_id)}
                  className="group grid items-center gap-4 rounded-[20px] border border-transparent bg-panel p-5 transition-colors hover:border-accent/30 lg:grid-cols-[1fr_auto] lg:px-6">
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
                    <span className="text-muted transition-transform group-hover:translate-x-0.5 group-hover:text-accent"><Icon name="right" size={18} /></span>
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
