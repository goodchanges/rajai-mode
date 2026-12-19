"use client";

import { Fragment, useEffect, useId, useRef, type CSSProperties, type ReactNode } from "react";

/** A four-petal buta, the stamp used across Jaipuri block-print quilts. */
function Buta({ color, accent }: { color: string; accent: string }) {
  return (
    <g>
      <ellipse cx="12" cy="7" rx="2.6" ry="4.2" fill={color} />
      <ellipse cx="12" cy="17" rx="2.6" ry="4.2" fill={color} />
      <ellipse cx="7" cy="12" rx="4.2" ry="2.6" fill={color} />
      <ellipse cx="17" cy="12" rx="4.2" ry="2.6" fill={color} />
      <circle cx="12" cy="12" r="1.9" fill={accent} />
    </g>
  );
}

/** A repeating block-print band, like the border of a rajai. */
export function PrintBand({ className = "", opacity = 0.14, color = "#c3cbf5" }:
  { className?: string; opacity?: number; color?: string }) {
  const id = useId().replace(/:/g, "");
  return (
    <svg aria-hidden="true" className={className} width="100%" height="28" style={{ opacity }}>
      <defs>
        <pattern id={id} width="28" height="28" patternUnits="userSpaceOnUse">
          <g transform="translate(2 2)"><Buta color={color} accent={color} /></g>
        </pattern>
      </defs>
      <rect width="100%" height="28" fill={`url(#${id})`} />
    </svg>
  );
}

/** Tilts its child in 3D toward the pointer. Still on touch and reduced motion. */
export function Tilt({ children, max = 8, className = "" }:
  { children: ReactNode; max?: number; className?: string }) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = box.current;
    if (!el || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    if (!window.matchMedia("(hover: hover) and (pointer: fine)").matches) return;
    let frame = 0;
    function move(event: PointerEvent) {
      const rect = el!.getBoundingClientRect();
      const x = (event.clientX - rect.left) / rect.width - 0.5;
      const y = (event.clientY - rect.top) / rect.height - 0.5;
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        el!.dataset.active = "";
        el!.style.setProperty("--ry", (x * max).toFixed(2) + "deg");
        el!.style.setProperty("--rx", (-y * max).toFixed(2) + "deg");
        el!.style.setProperty("--gx", ((x + 0.5) * 100).toFixed(1) + "%");
        el!.style.setProperty("--gy", ((y + 0.5) * 100).toFixed(1) + "%");
      });
    }
    function leave() {
      cancelAnimationFrame(frame);
      delete el!.dataset.active;
      el!.style.setProperty("--rx", "0deg");
      el!.style.setProperty("--ry", "0deg");
    }
    el.addEventListener("pointermove", move);
    el.addEventListener("pointerleave", leave);
    return () => {
      cancelAnimationFrame(frame);
      el.removeEventListener("pointermove", move);
      el.removeEventListener("pointerleave", leave);
    };
  }, [max]);
  return (
    <div ref={box} className={"tilt group/tilt relative " + className}>
      {children}
      <span aria-hidden="true"
        className="pointer-events-none absolute inset-0 rounded-[inherit] opacity-0 transition-opacity duration-300 group-data-[active]/tilt:opacity-100"
        style={{ background: "radial-gradient(circle at var(--gx,50%) var(--gy,50%), #ffffff40, transparent 55%)" }} />
    </div>
  );
}

/** Words rise in one after another, once, on first paint. */
export function RiseText({ text, className = "", delay = 0 }:
  { text: string; className?: string; delay?: number }) {
  return (
    <span className={className}>
      <span className="sr-only">{text}</span>
      <span aria-hidden="true">
        {text.split(" ").map((word, i) => (
          <Fragment key={i}>
            {i > 0 && " "}
            <span className="inline-block overflow-hidden pb-[0.12em] align-top">
              <span className="rise inline-block" style={{ "--i": i + delay } as CSSProperties}>{word}</span>
            </span>
          </Fragment>
        ))}
      </span>
    </span>
  );
}

/**
  The hero object: a block-printed rajai lying in 3D, with quilting stitches,
  a madder border and turmeric dots. It leans toward the pointer on desktop.
*/
export function Quilt({ className = "" }: { className?: string }) {
  const id = useId().replace(/:/g, "");
  const plane = useRef<HTMLDivElement>(null);
  const stage = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = stage.current;
    const quilt = plane.current;
    if (!el || !quilt) return;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    if (!window.matchMedia("(hover: hover) and (pointer: fine)").matches) return;
    let frame = 0;
    function move(event: PointerEvent) {
      const x = event.clientX / window.innerWidth - 0.5;
      const y = event.clientY / window.innerHeight - 0.5;
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        quilt!.style.setProperty("--lean-x", (52 - y * 8).toFixed(2) + "deg");
        quilt!.style.setProperty("--lean-z", (-8 + x * 10).toFixed(2) + "deg");
      });
    }
    window.addEventListener("pointermove", move, { passive: true });
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener("pointermove", move);
    };
  }, []);

  return (
    <div ref={stage} aria-hidden="true" className={"pointer-events-none [perspective:1100px] " + className}>
      <div ref={plane}
        className="quilt-plane relative mx-auto aspect-[1.35] w-[88%] rounded-[18px] transition-transform duration-700 ease-out [transform-style:preserve-3d]"
        style={{
          transform: "rotateX(var(--lean-x, 52deg)) rotateZ(var(--lean-z, -8deg))",
          animation: "quilt-in 1.1s cubic-bezier(0.2, 0.8, 0.2, 1) backwards",
          boxShadow: [1, 2, 3, 4, 5, 6, 7, 8].map((d) => `0 ${d * 2}px 0 ${d < 5 ? "#c9cfda" : "#b9c1ce"}`).join(",") +
            ", 0 40px 60px -20px #26346b55",
        }}>
        <svg className="absolute inset-0 h-full w-full overflow-hidden rounded-[18px]" viewBox="0 0 270 200"
          preserveAspectRatio="none">
          <defs>
            <pattern id={id + "b"} width="30" height="30" patternUnits="userSpaceOnUse">
              <g transform="translate(3 3)"><Buta color="#26346b" accent="#e2a72e" /></g>
            </pattern>
            <pattern id={id + "s"} width="15" height="15" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
              <line x1="0" y1="0" x2="0" y2="15" stroke="#26346b" strokeOpacity=".18" strokeWidth="1" strokeDasharray="3 3" />
            </pattern>
            <pattern id={id + "d"} width="10" height="10" patternUnits="userSpaceOnUse">
              <circle cx="5" cy="5" r="1.6" fill="#e2a72e" />
            </pattern>
          </defs>
          <rect width="270" height="200" fill="#f7f8fa" />
          <rect x="10" y="10" width="250" height="180" fill="#b5332a" />
          <rect x="10" y="10" width="250" height="180" fill={`url(#${id}d)`} opacity=".9" />
          <rect x="22" y="22" width="226" height="156" fill="#f7f8fa" />
          <rect x="22" y="22" width="226" height="156" fill={`url(#${id}b)`} opacity=".85" />
          <rect x="22" y="22" width="226" height="156" fill={`url(#${id}s)`} />
          <rect x="22" y="22" width="226" height="156" fill="none" stroke="#26346b" strokeWidth="1.2" strokeDasharray="4 3" />
        </svg>
        {/* The turned-down top edge, showing the plain indigo lining. */}
        <div className="absolute inset-x-0 top-0 h-[24%] rounded-t-[18px] bg-indigo"
          style={{ transform: "translateZ(3px)", boxShadow: "0 12px 16px -10px #141b33aa" }}>
          <div className="absolute inset-x-3 bottom-2 h-px"
            style={{ backgroundImage: "linear-gradient(90deg,#c3cbf5 55%,transparent 0)", backgroundSize: "8px 1px", opacity: 0.5 }} />
        </div>
      </div>
    </div>
  );
}
