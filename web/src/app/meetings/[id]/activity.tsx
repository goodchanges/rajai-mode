import Link from "next/link";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Icon } from "../../ui";
import type { Alert, Line } from "./use-meeting";

function elapsed(seconds: number) {
  const total = Math.floor(seconds);
  return String(Math.floor(total / 60)).padStart(2, "0") + ":" + String(total % 60).padStart(2, "0");
}

const panelHeight = "md:h-[clamp(18rem,calc(100svh-var(--panel-offset)),45rem)]";

function Speech({ lines }: { lines: Line[] | null }) {
  if (!lines?.length) {
    return <p className="note p-5">{lines ? "No speech recorded." : "Loading transcript…"}</p>;
  }
  return (
    <ol className="divide-y divide-line/70 px-4 sm:px-6">
      {lines.map((line) => (
        <li key={line.seq} className="line-in flex items-baseline gap-3 py-4 sm:gap-5">
          <span className="shrink-0 text-[13px] tabular-nums text-muted">{elapsed(line.start_s)}</span>
          <div className="min-w-0 wrap-anywhere">
            <p className="text-sm font-semibold text-accent">{line.speaker}</p>
            <p className="mt-1 leading-relaxed text-fg">{line.text}</p>
          </div>
        </li>
      ))}
    </ol>
  );
}

export function Transcript({ lines }: { lines: Line[] | null }) {
  const log = useRef<HTMLDivElement>(null);
  const [following, setFollowing] = useState(true);

  useLayoutEffect(() => {
    const box = log.current;
    if (following && box) box.scrollTop = box.scrollHeight;
  }, [following, lines]);

  return (
    <section className="panel flex flex-col overflow-hidden p-0 sm:p-0">
      <div className="flex min-h-16 items-center justify-between gap-2 border-b border-line px-4 sm:px-6">
        <h2 className="section-title"><Icon name="wave" size={23} />Transcript</h2>
        {!following && (
          <button className="flex min-h-11 cursor-pointer items-center gap-1 text-sm font-semibold text-accent"
            onClick={() => setFollowing(true)}>
            Latest <span className="rotate-90"><Icon name="arrow" size={16} /></span>
          </button>
        )}
      </div>
      <div ref={log} role="log" aria-label="Meeting transcript" tabIndex={0}
        className={panelHeight + " h-[clamp(18rem,38svh,28rem)] overflow-y-auto [scrollbar-width:thin] focus-visible:-outline-offset-2"}
        onScroll={({ currentTarget: box }) => {
          setFollowing(box.scrollHeight - box.scrollTop - box.clientHeight < 10);
        }}>
        {lines?.length === 0 ? <p className="note p-6">Waiting for someone to speak…</p> : <Speech lines={lines} />}
      </div>
    </section>
  );
}

export function FullTranscript({ lines }: { lines: Line[] | null }) {
  return (
    <details className="panel group overflow-hidden p-0 sm:p-0">
      <summary className="flex min-h-16 cursor-pointer list-none items-center gap-2.5 px-5 font-semibold focus-visible:-outline-offset-2 sm:px-6">
        <span className="text-accent"><Icon name="wave" /></span>
        Full transcript
        <span className="ml-auto text-muted transition-transform group-open:rotate-90"><Icon name="right" /></span>
      </summary>
      <div className="max-h-[65svh] overflow-y-auto border-t border-line [scrollbar-width:thin]" tabIndex={0}>
        <Speech lines={lines} />
      </div>
    </details>
  );
}

const levels = {
  call: ["Call", "bg-madder/12 text-danger", "phone"],
  notify: ["Notify", "bg-accent/10 text-accent", "bell"],
  summary: ["Summary", "bg-wash text-muted", "note"],
} as const;

function AlertCard({ alert, id, isNew }: { alert: Alert; id: string; isNew: boolean }) {
  const [highlight, setHighlight] = useState(isNew);
  const [label, color, icon] = levels[alert.level];
  useEffect(() => {
    if (!highlight) return;
    const timer = window.setTimeout(() => setHighlight(false), 5000);
    return () => window.clearTimeout(timer);
  }, [highlight]);

  return (
    <li>
      <Link href={"/alerts/" + encodeURIComponent(id) + "/" + encodeURIComponent(alert.alert_id)}
        className={"block rounded-xl border border-l-[3px] p-4 wrap-anywhere transition-colors hover:border-accent " +
          (alert.level === "call" ? "border-l-madder " : "border-l-indigo ") +
          (highlight ? "line-in border-accent bg-accent/10" : "border-transparent bg-wash")}>
        <div className="mb-3 flex items-center gap-2">
          <span className={"inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-[13px] font-semibold " + color}>
            <Icon name={icon} size={15} />{label}
          </span>
          {highlight && <span className="text-xs font-semibold text-accent">New</span>}
          <span className="ml-auto text-sm tabular-nums text-muted">{elapsed(alert.at_s)}</span>
          <Icon name="right" size={16} />
        </div>
        <p className="font-medium leading-snug">{alert.reason}</p>
        <blockquote className="mt-2 font-serif text-[0.95rem] leading-relaxed text-muted">
          “{alert.quote}”
        </blockquote>
      </Link>
    </li>
  );
}

function AlertList({ id, alerts }: { id: string; alerts: Alert[] }) {
  // Cards already in the first snapshot are history. New cards keep their
  // original timer when the next snapshot arrives three seconds later.
  const [existing] = useState(() => new Set(alerts.map((a) => a.alert_id)));
  if (!alerts.length) return null;
  return (
    <ul className="space-y-3 p-4" aria-live="polite">
      {alerts.map((alert) => (
        <AlertCard key={alert.alert_id} id={id} alert={alert} isNew={!existing.has(alert.alert_id)} />
      ))}
    </ul>
  );
}

export function Alerts({ id, alerts, live }: { id: string; alerts: Alert[] | null; live: boolean }) {
  return (
    <aside className="panel overflow-hidden p-0 sm:p-0">
      <h2 className="section-title min-h-16 border-b border-line px-5">
        <Icon name="bell" size={22} />Alerts
        {alerts && <span className="rounded-full bg-wash px-2.5 py-0.5 font-sans text-sm tabular-nums text-muted">{alerts.length}</span>}
      </h2>
      <div className={live ? panelHeight + " overflow-y-auto [overflow-anchor:none] [scrollbar-width:thin]" : undefined}>
        {alerts && <AlertList id={id} alerts={alerts} />}
        {!alerts?.length && (
          <p className="note px-5 pb-6 pt-5">{!alerts ? "Loading alerts…" : live ? "No alerts yet." : "No alerts fired."}</p>
        )}
      </div>
    </aside>
  );
}
