"use client";

import { type Ref, useCallback, useEffect, useImperativeHandle, useRef, useState } from "react";
import TapToPlay from "./tap-to-play";

// Loop a pair of short, gently faded tones without relying on background timers.
function startAlarm(context: AudioContext) {
  const rate = context.sampleRate;
  const buffer = context.createBuffer(1, rate * 2, rate);
  const samples = buffer.getChannelData(0);
  for (let i = 0; i < rate * 0.15; i++) {
    const t = i / rate;
    const tone = 0.22 * Math.sin(Math.PI * t / 0.15) * Math.sin(2 * Math.PI * 880 * t);
    samples[i] = tone;
    samples[i + Math.round(rate * 0.25)] = tone;
  }
  const source = context.createBufferSource();
  source.buffer = buffer;
  source.loop = true;
  source.connect(context.destination);
  source.start();
}

type Playback = {
  alarm?: AudioContext;
  check?: number;
  voice?: HTMLAudioElement;
  voiceUrl?: string;
};

type Props = {
  url: string | null;
  urgent: boolean;
  reason: string;
  quote: string;
  ref: Ref<{ stop: () => void }>;
};

// If the first tap precedes Polly, prime the same media element with 2 ms of silence.
const silence = "data:audio/wav;base64,UklGRjQAAABXQVZFZm10IBAAAAABAAEAQB8AAEAfAAABAAgAZGF0YRAAAACAgICAgICAgICAgICAgICA";

export default function VoicePlayer({ url, urgent, reason, quote, ref }: Props) {
  const playback = useRef<Playback | null>(null);
  const [playing, setPlaying] = useState(false);
  const [needsTap, setNeedsTap] = useState(false);
  const [error, setError] = useState(false);

  const stop = useCallback(() => {
    const current = playback.current;
    if (!current) return;
    playback.current = null;
    window.clearTimeout(current.check);
    current.voice?.pause();
    void current.alarm?.close();
    setPlaying(false);
    setNeedsTap(false);
  }, []);

  useImperativeHandle(ref, () => ({ stop }), [stop]);

  useEffect(() => {
    playback.current = {};
    window.addEventListener("pagehide", stop);
    return () => {
      window.removeEventListener("pagehide", stop);
      stop();
    };
  }, [stop]);

  const play = useCallback((current: Playback, gesture: boolean) => {
    if (!url && !(urgent && window.AudioContext)) return;
    setError(false);
    setPlaying(true);
    if (gesture) setNeedsTap(false);

    function blocked() {
      if (playback.current !== current) return;
      if (!gesture) {
        setNeedsTap(true);
      } else {
        // A persistent browser restriction must not trap the user behind the overlay.
        stop();
        setError(true);
      }
    }

    // Both APIs must start synchronously in the tap handler. A blocked resume()
    // can stay pending indefinitely, so check the context independently.
    if (urgent && window.AudioContext && (!current.alarm || gesture)) {
      if (!current.alarm) {
        current.alarm = new AudioContext();
        startAlarm(current.alarm);
      }
      const alarm = current.alarm;
      window.clearTimeout(current.check);
      // Prompt quickly on open, but allow a cold audio device to wake after a tap.
      current.check = window.setTimeout(() => {
        if (alarm.state === "suspended") blocked();
      }, gesture ? 5000 : 350);
      void alarm.resume().catch(blocked);
    }

    if (!url) {
      if (gesture) {
        current.voice = new Audio(silence);
        void current.voice.play().catch(() => {});
      }
      return;
    }

    const voice = (current.voice ??= new Audio());
    if (current.voiceUrl === url && !voice.paused) return;
    if (current.voiceUrl !== url) {
      current.voiceUrl = url;
      voice.src = url;
    }
    voice.onended = () => {
      if (!current.alarm && playback.current === current) stop();
    };
    void voice.play().catch((cause) => {
      if (playback.current !== current) return;
      if (cause.name === "NotAllowedError") {
        blocked();
      } else {
        if (!current.alarm) stop();
        setError(true);
      }
    });
  }, [stop, urgent, url]);

  useEffect(() => {
    // Stop and Join clear this session so a late voice URL cannot restart it.
    if (playback.current) play(playback.current, false);
  }, [play]);

  function playFromTap() {
    playback.current ??= {};
    play(playback.current, true);
  }

  if (!url && !playing && !error) return null;

  return (
    <>
      <button
        type="button"
        onClick={playing ? stop : playFromTap}
        className={`action ${playing ? "bg-rose-200 text-rose-950" : "bg-white/10 hover:bg-white/15"}`}
      >
        <svg aria-hidden="true" width="20" height="20" viewBox="0 0 20 20" fill="currentColor">
          {playing ? <rect x="3" y="3" width="14" height="14" rx="2" /> :
            <path d="M5 3a1 1 0 0 1 1.5-.86l11 7a1 1 0 0 1 0 1.72l-11 7A1 1 0 0 1 5 17Z" />}
        </svg>
        {playing ? (urgent ? "Stop alarm" : "Stop voice message") : "Play voice message"}
      </button>
      {needsTap && (
        <TapToPlay reason={reason} quote={quote} onPlay={playFromTap} onStop={stop} />
      )}
      {error && (
        <p role="alert" className="text-center text-sm text-rose-200">
          Couldn’t play the message. Reload the page to get a fresh audio link.
        </p>
      )}
    </>
  );
}
