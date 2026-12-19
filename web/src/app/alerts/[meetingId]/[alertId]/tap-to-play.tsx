import { useEffect, useId, useRef } from "react";
import { Icon } from "../../../ui";

type Props = {
  reason: string;
  quote: string;
  onPlay: () => void;
  onStop: () => void;
};

export default function TapToPlay({ reason, quote, onPlay, onStop }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const description = useId();
  const prompt = "Tap anywhere to hear the alert";

  useEffect(() => {
    const modal = dialog.current!;
    modal.showModal();
    return () => modal.close();
  }, []);

  return (
    <dialog ref={dialog} onCancel={onStop} aria-label="Meeting alert"
      className="fixed inset-0 m-0 h-dvh max-h-none w-full max-w-none overflow-hidden bg-[#790f22] p-0 text-white">
      <button type="button" onClick={onPlay} aria-label={prompt} aria-describedby={description}
        className="relative block h-full w-full cursor-pointer text-center"
        style={{ outlineOffset: "-6px" }}>
        <span aria-hidden="true"
          className="absolute inset-0 bg-[radial-gradient(ellipse_at_50%_35%,#ed3845,#b00e25_55%,#860b21)] motion-safe:animate-pulse" />
        <span className="relative flex h-full flex-col overflow-y-auto overscroll-contain px-6 py-12">
          <span className="m-auto block w-full max-w-md">
            <span className="mx-auto mb-9 grid size-20 place-items-center rounded-full bg-white text-[#b00e25] shadow-[0_0_0_10px_#ffffff20,0_0_0_21px_#ffffff10]">
              <Icon name="wave" size={40} />
            </span>
            <span className="block text-[2.25rem] leading-[1.08] font-bold tracking-tight text-balance sm:text-5xl">
              {prompt}
            </span>
            <span id={description} className="mt-7 block wrap-anywhere">
              <span className="block text-lg leading-snug font-medium text-pretty">{reason}</span>
              <span className="mt-4 block rounded-2xl bg-black/20 px-5 py-4 text-base leading-relaxed text-pretty">
                “{quote}”
              </span>
            </span>
          </span>
        </span>
      </button>
    </dialog>
  );
}
