"use client";

import { type Ref, useCallback, useEffect, useImperativeHandle, useRef, useState } from "react";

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

type Playback = { voice: HTMLAudioElement; alarm?: AudioContext };

type Props = {
  url: string;
  urgent: boolean;
  ref: Ref<{ stop: () => void }>;
};

export default function VoicePlayer({ url, urgent, ref }: Props) {
  const playback = useRef<Playback | null>(null);
  const [playing, setPlaying] = useState(false);
  const [error, setError] = useState(false);

  const stop = useCallback(() => {
    const current = playback.current;
    if (!current) return;
    playback.current = null;
    current.voice.pause();
    void current.alarm?.close();
    setPlaying(false);
  }, []);

  useImperativeHandle(ref, () => ({ stop }), [stop]);

  useEffect(() => {
    window.addEventListener("pagehide", stop);
    return () => {
      window.removeEventListener("pagehide", stop);
      stop();
    };
  }, [stop]);

  async function play() {
    const current: Playback = { voice: new Audio(url) };
    playback.current = current;
    setError(false);
    setPlaying(true);
    current.voice.onended = () => {
      if (!current.alarm && playback.current === current) stop();
    };
    try {
      // Start both audio APIs within the original user gesture.
      if (urgent && window.AudioContext) {
        current.alarm = new AudioContext();
        startAlarm(current.alarm);
      }
      await Promise.all([current.voice.play(), current.alarm?.resume()]);
    } catch {
      if (playback.current === current) {
        stop();
        setError(true);
      }
    }
  }

  return (
    <>
      <button
        type="button"
        onClick={playing ? stop : play}
        className={`action ${playing ? "bg-rose-200 text-rose-950" : "bg-white/10 hover:bg-white/15"}`}
      >
        <svg aria-hidden="true" width="20" height="20" viewBox="0 0 20 20" fill="currentColor">
          {playing ? <rect x="3" y="3" width="14" height="14" rx="2" /> :
            <path d="M5 3a1 1 0 0 1 1.5-.86l11 7a1 1 0 0 1 0 1.72l-11 7A1 1 0 0 1 5 17Z" />}
        </svg>
        {playing ? (urgent ? "Stop alarm" : "Stop voice message") : "Play voice message"}
      </button>
      {error && (
        <p role="alert" className="text-center text-sm text-rose-200">
          Couldn’t play the message. Reload the page to get a fresh audio link.
        </p>
      )}
    </>
  );
}
