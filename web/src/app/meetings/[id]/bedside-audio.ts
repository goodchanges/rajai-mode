export type BedsideAudio = {
  ready: Promise<void>;
  ring: (level: "call" | "notify") => Promise<void>;
  speak: (url: string) => Promise<void>;
  stop: () => void;
  dispose: () => void;
};

// Leave the start silent for browsers that ignore volume changes during unlock.
const leadIn = 0.25;

function makeTone(loop: boolean) {
  const rate = 16000;
  const samples = rate * (loop ? 2 : 0.5);
  const wav = new DataView(new ArrayBuffer(44 + samples * 2));
  // 16-bit mono PCM, little-endian.
  wav.setUint32(0, 0x52494646); // RIFF
  wav.setUint32(4, wav.byteLength - 8, true);
  wav.setUint32(8, 0x57415645); // WAVE
  wav.setUint32(12, 0x666d7420); // fmt
  wav.setUint32(16, 16, true);
  wav.setUint16(20, 1, true);
  wav.setUint16(22, 1, true);
  wav.setUint32(24, rate, true);
  wav.setUint32(28, rate * 2, true);
  wav.setUint16(32, 2, true);
  wav.setUint16(34, 16, true);
  wav.setUint32(36, 0x64617461); // data
  wav.setUint32(40, samples * 2, true);

  const notes = loop ? [880, 1175, 880] : [660, 988];
  notes.forEach((hz, index) => {
    const start = rate * ((loop ? leadIn : 0) + index * 0.25);
    const length = rate * (loop ? 0.18 : 0.24);
    for (let i = 0; i < length; i++) {
      const fade = Math.min(1, i / 120, (length - i) / 160);
      const amplitude = loop ? 30000 : 17000 * Math.exp(-3 * i / length);
      const sample = amplitude * fade * Math.sin(2 * Math.PI * hz * i / rate);
      wav.setInt16(44 + (start + i) * 2, sample, true);
    }
  });
  return URL.createObjectURL(new Blob([wav.buffer], { type: "audio/wav" }));
}

async function unlock(player: HTMLAudioElement) {
  player.volume = 0;
  await player.play();
  player.pause();
  player.volume = 1;
}

// Called directly by the arm button. Both play() calls must happen before any await.
export function armAudio(): BedsideAudio {
  const session = (navigator as Navigator & { audioSession?: { type: string } }).audioSession;
  const previous = session?.type;
  function setSession(type?: string) {
    if (!session || !type) return;
    try { session.type = type; } catch { /* A browser can deny this preference. */ }
  }

  const alarm = makeTone(true);
  const chime = makeTone(false);
  const sound = new Audio(alarm);
  const voice = new Audio(alarm);
  sound.loop = true;
  setSession("playback");
  let unlocked = false;
  const ready = Promise.all([unlock(sound), unlock(voice)]).then(() => { unlocked = true; });
  let active: object | null = null;
  let disposed = false;

  function stop() {
    active = null;
    sound.pause();
    voice.pause();
  }

  return {
    ready,
    async ring(level) {
      if (disposed) return;
      const token = {};
      active = token;
      if (!unlocked) await ready;
      if (active !== token) return;
      voice.pause();
      sound.loop = level === "call";
      const url = sound.loop ? alarm : chime;
      if (sound.src !== url) sound.src = url;
      sound.currentTime = sound.loop ? leadIn : 0;
      await sound.play();
    },
    async speak(url) {
      const token = active;
      if (!token) return;
      if (!unlocked) await ready;
      if (active !== token) return;
      voice.src = url;
      await voice.play();
    },
    stop,
    dispose() {
      if (disposed) return;
      disposed = true;
      stop();
      URL.revokeObjectURL(alarm);
      URL.revokeObjectURL(chime);
      setSession(previous);
    },
  };
}
