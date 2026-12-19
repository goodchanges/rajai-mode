"use client";

import { useEffect, useState } from "react";
import { PrintBand } from "../art";

const labels = {
  checking: "Checking this device…",
  ready: "Turn on alerts on this device",
  saving: "Turning on alerts…",
  subscribed: "Alerts are on for this device",
  unsupported: "Alerts unavailable",
  denied: "Permission denied",
  error: "Try again",
};

type Status = keyof typeof labels;

function applicationKey(value: string) {
  const base64 = value.replace(/-/g, "+").replace(/_/g, "/");
  const bytes = atob(base64.padEnd(Math.ceil(base64.length / 4) * 4, "="));
  return Uint8Array.from(bytes, (char) => char.charCodeAt(0));
}

async function save(subscription: PushSubscription) {
  const response = await fetch("/api/backend/users/me/push-subscriptions", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(subscription),
  });
  if (!response.ok) throw new Error("Could not save subscription");
}

async function deviceStatus(): Promise<Status> {
  if (!window.isSecureContext || !("serviceWorker" in navigator) ||
      !("Notification" in window) || !("PushManager" in window)) {
    return "unsupported";
  }
  if (Notification.permission === "denied") return "denied";
  if (Notification.permission !== "granted") return "ready";
  const registration = await navigator.serviceWorker.getRegistration();
  const subscription = await registration?.pushManager.getSubscription();
  if (!subscription) return "ready";
  // A previous attempt may have subscribed locally but failed to reach the API.
  await save(subscription);
  return "subscribed";
}

export default function Settings() {
  const [status, setStatus] = useState<Status>("checking");

  useEffect(() => {
    let current = true;
    deviceStatus()
      .catch(() => "error" as const)
      .then((next) => { if (current) setStatus(next); });
    return () => { current = false; };
  }, []);

  async function enable() {
    setStatus("saving");
    try {
      // Request permission in the tap handler, before waiting on the network.
      const permission = await Notification.requestPermission();
      if (permission !== "granted") {
        setStatus(permission === "denied" ? "denied" : "ready");
        return;
      }
      const [config] = await Promise.all([
        fetch("/api/backend/public-config", { cache: "no-store" }),
        navigator.serviceWorker.register("/sw.js"),
      ]);
      if (!config.ok) throw new Error("Configuration unavailable");
      const { vapid_public_key: key } = await config.json();
      if (!key) throw new Error("Missing public key");
      const worker = await navigator.serviceWorker.ready;
      const subscription = await worker.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: applicationKey(key),
      });
      await save(subscription);
      setStatus("subscribed");
    } catch {
      setStatus(Notification.permission === "denied" ? "denied" : "error");
    }
  }

  const active = status === "subscribed";
  const actionable = status === "ready" || status === "error";
  const descriptions: Partial<Record<Status, string>> = {
    unsupported: "This browser doesn’t support push alerts here. Use a supported browser over HTTPS.",
    denied: "Notifications are blocked. Allow them in your browser settings, then reopen this page.",
    subscribed: "You’ll get a notification here when you’re needed in a meeting.",
    error: "We couldn’t set up alerts. Check your connection and try again.",
  };

  return (
    <section className="compact-panel">
      <div aria-hidden="true" className="night relative grid aspect-[12/5] place-items-center overflow-hidden bg-night">
        <div className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2">
          <div className="breathe size-40 rounded-full bg-[radial-gradient(circle,#c3cbf555,transparent_70%)]" />
        </div>
        <svg width="56" height="56" viewBox="0 0 36 36" className="relative">
          <path d="M17 3A15 15 0 1 0 33 21 13 13 0 0 1 17 3Z" fill="#c3cbf5" />
          <circle cx="27" cy="9" r="2.6" fill="#e2a72e" />
        </svg>
        <PrintBand className="absolute inset-x-0 bottom-0" opacity={0.18} />
      </div>
      <div className="px-6 pb-8 pt-3 text-center sm:px-10 sm:pb-10">
        <h1 className="mt-3 font-serif text-[2rem] leading-tight sm:text-4xl">
          Meeting alerts
        </h1>
        <p role="status" className="mt-3 text-balance leading-relaxed text-muted">
          {descriptions[status] ?? "Get a notification when someone needs you in a meeting."}
        </p>
        <button
          type="button"
          disabled={!actionable}
          onClick={enable}
          className={`action mt-7 ${active ? "bg-good/10 text-good" :
            actionable ? "primary" : "bg-wash text-muted"}`}
        >
          <svg aria-hidden="true" width="21" height="21" viewBox="0 0 24 24" fill="none"
            stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            {active ? <path d="m4 12 5 5L20 6" /> : (
              <path d="M18 9a6 6 0 0 0-12 0c0 6-2.5 6-2.5 8h17C20.5 15 18 15 18 9M10 20a2.5 2.5 0 0 0 4 0M12 2v1" />
            )}
          </svg>
          {labels[status]}
        </button>
        <p className="mx-auto mt-5 max-w-xs text-pretty text-sm leading-relaxed text-muted">
          On iPhone, add this site to your Home Screen first, then open it from there.
        </p>
      </div>
    </section>
  );
}
