import { useEffect, useRef, useState } from "react";

/** Microphone recorder with a live analyser: level (0..1) for the orb, frequency bars for the waveform. */
export function useRecorder(onDone: (b: Blob, ms: number) => void) {
  const [recording, setRecording] = useState(false);
  const [arming, setArming] = useState(false); // pressed, waiting for the microphone (permission / device)
  const stopAsap = useRef(false);
  const [error, setError] = useState<string | null>(null);
  const analyser = useRef<AnalyserNode | null>(null);
  const mr = useRef<MediaRecorder | null>(null);
  const ctx = useRef<AudioContext | null>(null);
  const t0 = useRef(0);

  const start = async () => {
    setError(null);
    setArming(true);
    stopAsap.current = false;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
      const ac = new AudioContext();
      const src = ac.createMediaStreamSource(stream);
      const an = ac.createAnalyser();
      an.fftSize = 256;
      an.smoothingTimeConstant = 0.75;
      src.connect(an);
      analyser.current = an;
      ctx.current = ac;
      const mime = MediaRecorder.isTypeSupported("audio/webm") ? "audio/webm" : "audio/mp4";
      const rec = new MediaRecorder(stream, { mimeType: mime });
      const chunks: Blob[] = [];
      rec.ondataavailable = (e) => e.data.size && chunks.push(e.data);
      rec.onstop = () => {
        stream.getTracks().forEach((t) => t.stop());
        ac.close().catch(() => {});
        analyser.current = null;
        onDone(new Blob(chunks, { type: mime }), performance.now() - t0.current);
      };
      t0.current = performance.now();
      rec.start();
      mr.current = rec;
      setArming(false);
      setRecording(true);
      if (stopAsap.current) setTimeout(() => stop(), 400); // key released while the mic was starting
    } catch (e: any) {
      setArming(false);
      setError(e?.name === "NotAllowedError" ? "microphone blocked: allow it in the browser's site settings" : e?.message || String(e));
    }
  };
  const stop = () => {
    if (!mr.current) {
      stopAsap.current = true;
      return;
    }
    mr.current?.state === "recording" && mr.current.stop();
    mr.current = null;
    setRecording(false);
  };
  const cancel = () => {
    if (mr.current) {
      mr.current.onstop = () => {};
      mr.current.stream.getTracks().forEach((t) => t.stop());
      mr.current.stop();
    }
    ctx.current?.close().catch(() => {});
    analyser.current = null;
    mr.current = null;
    setRecording(false);
  };
  return { recording, arming, error, analyser, start, stop, cancel, t0 };
}

/** Live waveform: mirrored frequency bars drawn straight to a canvas (no React re-render per frame). */
export function Waveform({ analyser, color = "#fde68a", height = 36 }: { analyser: React.MutableRefObject<AnalyserNode | null>; color?: string; height?: number }) {
  const cv = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    let raf = 0;
    const draw = () => {
      raf = requestAnimationFrame(draw);
      const c = cv.current;
      const an = analyser.current;
      if (!c) return;
      const g = c.getContext("2d")!;
      const w = (c.width = c.clientWidth * devicePixelRatio);
      const h = (c.height = c.clientHeight * devicePixelRatio);
      g.clearRect(0, 0, w, h);
      const n = 48;
      const data = new Uint8Array(an ? an.frequencyBinCount : n);
      an?.getByteFrequencyData(data);
      const bw = w / n;
      g.fillStyle = color;
      for (let i = 0; i < n; i++) {
        const v = an ? data[Math.floor((i / n) * data.length * 0.7)] / 255 : 0.05;
        const bh = Math.max(2 * devicePixelRatio, v * h * 0.95);
        const x = i * bw + bw * 0.2;
        g.globalAlpha = 0.45 + v * 0.55;
        g.beginPath();
        g.roundRect(x, (h - bh) / 2, bw * 0.6, bh, bw * 0.3);
        g.fill();
      }
    };
    draw();
    return () => cancelAnimationFrame(raf);
  }, [analyser, color]);
  return <canvas ref={cv} style={{ width: "100%", height }} />;
}

/** Floating voice orb: scales and glows with the speaker's loudness; ripples while listening. */
export function VoiceOrb({ analyser, label }: { analyser: React.MutableRefObject<AnalyserNode | null>; label: string }) {
  const orb = useRef<HTMLDivElement>(null);
  useEffect(() => {
    let raf = 0;
    const data = new Uint8Array(128);
    let lvl = 0;
    const loop = () => {
      raf = requestAnimationFrame(loop);
      const an = analyser.current;
      if (an) {
        an.getByteTimeDomainData(data);
        let s = 0;
        for (const x of data) s += ((x - 128) / 128) ** 2;
        lvl = lvl * 0.7 + Math.min(1, Math.sqrt(s / data.length) * 4) * 0.3;
      }
      if (orb.current) {
        orb.current.style.setProperty("--lvl", lvl.toFixed(3));
      }
    };
    loop();
    return () => cancelAnimationFrame(raf);
  }, [analyser]);
  return (
    <div className="pointer-events-none flex flex-col items-center gap-3 floaty">
      <div ref={orb} className="relative w-36 h-36" style={{ ["--lvl" as any]: 0 }}>
        <div className="absolute inset-0 rounded-full ripple" style={{ background: "radial-gradient(circle, rgba(251,191,36,.35), transparent 70%)" }} />
        <div className="absolute inset-0 rounded-full ripple" style={{ animationDelay: ".6s", background: "radial-gradient(circle, rgba(167,139,250,.30), transparent 70%)" }} />
        <div className="absolute inset-0 rounded-full ripple" style={{ animationDelay: "1.2s", background: "radial-gradient(circle, rgba(96,165,250,.28), transparent 70%)" }} />
        <div
          className="absolute inset-3 rounded-full spin-slow"
          style={{
            background: "conic-gradient(from 0deg, #fbbf24, #f472b6, #a78bfa, #60a5fa, #34d399, #fbbf24)",
            filter: "blur(10px)",
            transform: "scale(calc(0.85 + var(--lvl) * 0.5))",
            transition: "transform 80ms linear",
          }}
        />
        <div
          className="absolute inset-7 rounded-full"
          style={{ background: "radial-gradient(circle at 35% 30%, #fff, #fde68a 35%, #f59e0b 80%)", transform: "scale(calc(0.9 + var(--lvl) * 0.35))", transition: "transform 80ms linear", boxShadow: "0 0 calc(20px + var(--lvl) * 60px) rgba(251,191,36,.7)" }}
        />
      </div>
      <div className="text-white/90 text-sm font-medium tracking-wide">{label}</div>
    </div>
  );
}

/** Small equaliser shown while an answer is being spoken. */
export function SpeakingEq() {
  return (
    <span className="eq inline-flex items-end h-3.5 text-amber-300" aria-label="speaking">
      <span />
      <span />
      <span />
      <span />
    </span>
  );
}
