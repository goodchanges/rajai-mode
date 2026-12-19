import { useEffect, useRef, useState } from "react";
import type { Meeting } from "../../meeting";

export type Line = { seq: number; speaker: string; text: string; start_s: number };
export type Alert = {
  alert_id: string;
  level: "call" | "notify" | "summary";
  reason: string;
  quote: string;
  at_s: number;
  created_at: string;
};

// Preserve cancellation in browsers without support for combining signals.
export function withTimeout(signal: AbortSignal, ms: number) {
  return AbortSignal.any?.([signal, AbortSignal.timeout(ms)]) ?? signal;
}

// Each feed has one request at a time. A successful final read ends its loop.
// Changing the key cancels stale work, including a live read overtaken by “ended”.
function usePoll(key: string | number | null, interval: number, load: (signal: AbortSignal) => Promise<boolean>) {
  const [retrying, setRetrying] = useState(false);
  // Keep the latest cursor and status without resetting either polling interval.
  const read = useRef(load);
  useEffect(() => { read.current = load; }, [load]);

  useEffect(() => {
    if (key === null) return;
    let timer: number;
    let request: AbortController | undefined;
    let done = false;

    async function poll() {
      const current = new AbortController();
      request = current;
      const started = Date.now();
      try {
        const repeat = await read.current(withTimeout(current.signal, 12000));
        if (current.signal.aborted) return;
        setRetrying(false);
        done = !repeat;
      } catch {
        if (current.signal.aborted) return;
        setRetrying(true);
      }
      if (!done) timer = window.setTimeout(poll, Math.max(0, interval - (Date.now() - started)));
    }

    function pause() {
      window.clearTimeout(timer);
      request?.abort();
    }
    function onVisibility() {
      pause();
      if (!document.hidden && !done) void poll();
    }
    document.addEventListener("visibilitychange", onVisibility);
    onVisibility();
    return () => {
      document.removeEventListener("visibilitychange", onVisibility);
      pause();
    };
  }, [key, interval]);

  return key !== null && retrying;
}

export async function get<T>(path: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(path, { signal, cache: "no-store" });
  if (!response.ok) throw new Error("Unable to load meeting data");
  const data: T = await response.json();
  signal.throwIfAborted();
  return data;
}

export function useMeeting(path: string, armed: boolean) {
  const [meeting, setMeeting] = useState<Meeting | null>(null);
  const [missing, setMissing] = useState(false);
  const [revision, setRevision] = useState(0);
  const [lines, setLines] = useState<Line[] | null>(null);
  const [alerts, setAlerts] = useState<Alert[] | null>(null);
  const phase = meeting?.status === "live" || meeting?.status === "ended" ? meeting.status : null;

  const bedside = armed && (meeting?.status === "joining" || phase === "live");

  const meetingError = usePoll(revision, 3000, async (signal) => {
    const response = await fetch(path, { signal, cache: "no-store" });
    signal.throwIfAborted();
    if (response.status === 404) {
      setMeeting(null);
      setMissing(true);
      return false;
    }
    if (!response.ok) throw new Error("Unable to load meeting");
    const next: Meeting = await response.json();
    signal.throwIfAborted();
    // The API signs a new URL for the same photo on every read. Keep the
    // loaded image while we poll so the browser doesn't download it every 3s.
    setMeeting((previous) => previous?.selfie_url && next.selfie_url && previous.status === next.status
      ? { ...next, selfie_url: previous.selfie_url }
      : next);
    return ["scheduled", "joining", "live"].includes(next.status);
  });

  const transcriptError = usePoll(bedside ? null : phase, 2000, async (signal) => {
    // The API caps each page at 500 lines by default, including on a direct visit.
    let after = lines?.at(-1)?.seq ?? -1;
    while (true) {
      const page = await get<Line[]>(path + "/transcript?after_seq=" + after, signal);
      if (page.length || !lines) {
        setLines((previous) => {
          const last = previous?.at(-1)?.seq ?? -1;
          return [...(previous ?? []), ...page.filter((line) => line.seq > last)];
        });
      }
      const last = page.at(-1);
      if (page.length < 500 || !last || last.seq <= after) break;
      after = last.seq;
    }
    return phase === "live";
  });

  const alertsError = usePoll(bedside ? "bedside" : phase, bedside ? 2000 : 3000, async (signal) => {
    const next = await get<Alert[]>(path + "/alerts", signal);
    setAlerts(next.sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at) || b.at_s - a.at_s));
    return bedside || phase === "live";
  });

  return {
    meeting, missing, lines, alerts,
    reconnecting: meetingError || transcriptError || alertsError,
    refresh: () => setRevision((n) => n + 1),
  };
}
