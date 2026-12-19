import { useEffect, useRef, useState } from "react";
import type { BedsideAudio } from "./bedside-audio";
import { type Alert, get, withTimeout } from "./use-meeting";

export type Session = {
  audio: BedsideAudio;
  since: number;
  seen: Set<string>;
};

type Wake = Pick<Alert, "alert_id" | "level" | "reason" | "quote">;
type Detail = Wake & { audio_url?: string | null };

// Both delivery paths share one set for the entire time the alarm is armed.
export function useBedsideAlerts(session: Session, id: string, alerts: Alert[] | null) {
  const firstSnapshot = useRef(true);
  const [queue, setQueue] = useState<Wake[]>([]);
  const current = queue[0];
  useEffect(() => {
    function receive(alert: Wake) {
      if (alert.level !== "call" && alert.level !== "notify") return;
      if (session.seen.has(alert.alert_id)) return;
      session.seen.add(alert.alert_id);
      setQueue((pending) => {
        // Interrupt only the visible chime. Keep unseen notifications from
        // the same poll behind the call, even when React batches these updates.
        if (alert.level === "call") {
          const calls = pending.filter((item) => item.level === "call");
          const waiting = pending.filter((item) => item.level === "notify" && item !== current);
          return [...calls, alert, ...waiting];
        }
        return [...pending, alert];
      });
    }

    function onPush({ data }: MessageEvent) {
      if (data?.meeting_id !== id || typeof data.alert_id !== "string" || !data.alert_id) return;
      receive({ alert_id: data.alert_id, level: data.level, reason: data.body, quote: "" });
    }
    navigator.serviceWorker?.addEventListener("message", onPush);
    // On a direct visit the first snapshot can arrive after the arm gesture.
    for (const alert of [...(alerts ?? [])].reverse()) {
      if (firstSnapshot.current && Date.parse(alert.created_at) < session.since) session.seen.add(alert.alert_id);
      else receive(alert);
    }
    if (alerts) firstSnapshot.current = false;
    return () => navigator.serviceWorker?.removeEventListener("message", onPush);
  }, [alerts, current, id, session]);

  const dismiss = () => setQueue((pending) => pending.slice(1));
  // An unattended notification should not delay another one indefinitely.
  const shownAt = useRef(0);
  useEffect(() => { shownAt.current = Date.now(); }, [current]);
  useEffect(() => {
    if (current?.level !== "notify" || queue.length < 2) return;
    const timer = window.setTimeout(dismiss, Math.max(0, shownAt.current + 8000 - Date.now()));
    return () => window.clearTimeout(timer);
  }, [current, queue.length]);

  return { current, dismiss };
}

// A push has the reason but no quote or voice. Read the alert immediately,
// then wait for Polly without holding up the locally generated alarm.
export function useRinging(audio: BedsideAudio, path: string, alert: Wake | undefined) {
  const [detail, setDetail] = useState<Detail | null>(null);
  const [muted, setMuted] = useState<Wake | null>(null);
  const [blocked, setBlocked] = useState(false);
  const active = alert !== muted ? alert : undefined;

  useEffect(() => {
    if (!active || active.level === "summary") return;
    const controller = new AbortController();
    const { signal } = controller;
    let timer: number;
    const until = Date.now() + 30000;
    const url = path + "/alerts/" + encodeURIComponent(active.alert_id);
    setBlocked(false);
    const started = audio.ring(active.level).catch(() => {
      if (!signal.aborted) setBlocked(true);
    });

    async function loadVoice() {
      let next: Detail | undefined;
      try {
        next = await get<Detail>(url, withTimeout(signal, 6000));
        setDetail(next);
      } catch {
        if (signal.aborted) return;
      }
      if (next?.audio_url) {
        await started;
        if (!signal.aborted) await audio.speak(next.audio_url).catch(() => {
          if (!signal.aborted) setBlocked(true);
        });
      } else if (Date.now() < until) {
        timer = window.setTimeout(loadVoice, 2000);
      }
    }
    void loadVoice();
    return () => {
      controller.abort();
      window.clearTimeout(timer);
      audio.stop();
    };
  }, [audio, path, active]);

  const info = detail && detail.alert_id === alert?.alert_id ? detail : null;
  function retry() {
    if (!active || active.level === "summary") return;
    setBlocked(false);
    const ring = audio.ring(active.level);
    const voice = info?.audio_url && audio.speak(info.audio_url);
    void Promise.all([ring, voice]).catch(() => setBlocked(true));
  }

  return {
    quote: info?.quote || alert?.quote,
    stop: () => { audio.stop(); setMuted(alert ?? null); },
    retry: active && blocked ? retry : null,
  };
}
