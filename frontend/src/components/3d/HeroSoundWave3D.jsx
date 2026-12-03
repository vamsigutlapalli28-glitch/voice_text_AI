import { useEffect, useRef, useState } from 'react';
import { AudioLines, Globe, Mic, Sparkles } from 'lucide-react';

const FLOATING_LANG_CHIPS = [
  { code: 'EN', native: 'English' },
  { code: 'TE', native: 'తెలుగు' },
  { code: 'HI', native: 'हिन्दी' },
  { code: 'TA', native: 'தமிழ்' },
];

export default function HeroSoundWave3D({
  modelLabel = 'gemini-3.5-transcribe',
  apiConnected = false,
}) {
  const canvasRef = useRef(null);
  const [pointer, setPointer] = useState({ rx: 0, ry: 0 });
  const [canvasReady, setCanvasReady] = useState(true);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) {
      setCanvasReady(false);
      return undefined;
    }

    const reducedMotion =
      typeof window !== 'undefined' &&
      typeof window.matchMedia === 'function' &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const isJsdom = typeof navigator !== 'undefined' && /jsdom/i.test(navigator.userAgent || '');
    if (reducedMotion || isJsdom) {
      setCanvasReady(false);
      return undefined;
    }

    let ctx = null;
    try {
      ctx = canvas.getContext('2d');
    } catch {
      ctx = null;
    }
    if (!ctx) {
      setCanvasReady(false);
      return undefined;
    }

    let animId = 0;
    let phase = 0;

    const drawWave3D = () => {
      phase += 0.032;
      const w = canvas.width;
      const h = canvas.height;
      ctx.clearRect(0, 0, w, h);

      // Draw three depth-layered 3D sinusoidal ribbons
      const layers = [
        { amp: 24, freq: 0.024, speed: 1.0, yBase: h * 0.52, color: 'rgba(167, 139, 250, 0.85)', glow: 'rgba(124, 58, 237, 0.45)' },
        { amp: 18, freq: 0.032, speed: 1.4, yBase: h * 0.48, color: 'rgba(56, 189, 248, 0.85)', glow: 'rgba(59, 130, 246, 0.45)' },
        { amp: 13, freq: 0.018, speed: 0.75, yBase: h * 0.56, color: 'rgba(52, 211, 153, 0.65)', glow: 'rgba(16, 185, 129, 0.3)' },
      ];

      for (const layer of layers) {
        ctx.save();
        ctx.beginPath();
        ctx.strokeStyle = layer.color;
        ctx.lineWidth = 2.4;
        ctx.shadowColor = layer.glow;
        ctx.shadowBlur = 12;

        for (let x = 0; x <= w; x += 6) {
          const norm = x / w;
          const envelope = Math.sin(norm * Math.PI);
          const y =
            layer.yBase +
            Math.sin(x * layer.freq + phase * layer.speed) * layer.amp * envelope +
            Math.cos(x * 0.012 - phase * 0.8) * 7 * envelope;
          if (x === 0) ctx.moveTo(x, y);
          else ctx.lineTo(x, y);
        }
        ctx.stroke();
        ctx.restore();
      }

      // Draw orbiting audio nodes in 3D perspective
      for (let i = 0; i < 16; i += 1) {
        const angle = phase * 0.65 + (i / 16) * Math.PI * 2;
        const depth = (Math.sin(angle) + 1) / 2;
        const px = w * 0.5 + Math.cos(angle) * (w * 0.34);
        const py = h * 0.5 + Math.sin(angle * 2) * (h * 0.19);
        const r = 1.6 + depth * 2.4;
        ctx.beginPath();
        ctx.fillStyle = i % 2 === 0 ? `rgba(167, 139, 250, ${0.35 + depth * 0.55})` : `rgba(56, 189, 248, ${0.35 + depth * 0.55})`;
        ctx.arc(px, py, r, 0, Math.PI * 2);
        ctx.fill();
      }

      animId = window.requestAnimationFrame(drawWave3D);
    };

    animId = window.requestAnimationFrame(drawWave3D);
    return () => window.cancelAnimationFrame(animId);
  }, []);

  const handleMouseMove = (e) => {
    const rect = e.currentTarget.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const px = (e.clientX - rect.left) / rect.width;
    const py = (e.clientY - rect.top) / rect.height;
    setPointer({
      rx: Number(((0.5 - py) * 9).toFixed(2)),
      ry: Number(((px - 0.5) * 9).toFixed(2)),
    });
  };

  return (
    <div
      className="hero-3d-stage card"
      aria-label="VoiceText AI interface preview"
      onMouseMove={handleMouseMove}
      onMouseLeave={() => setPointer({ rx: 0, ry: 0 })}
      style={{
        transform: `perspective(1200px) rotateX(${pointer.rx}deg) rotateY(${pointer.ry}deg)`,
      }}
    >
      <div className="hero-visual-header">
        <div className="hero-visual-dots" aria-hidden="true">
          <span />
          <span />
          <span />
        </div>
        <span className="hero-visual-label">
          <AudioLines size={14} className="accent-icon" /> VoiceText AI 3D Engine
        </span>
        <span className="status-pill status-pill-online">
          {apiConnected ? 'Online Engine' : 'Cloud Ready'}
        </span>
      </div>

      <div className="hero-3d-viewport">
        {canvasReady ? (
          <canvas
            ref={canvasRef}
            width={440}
            height={176}
            className="hero-3d-canvas"
            aria-label="3D sound-wave visualization"
          />
        ) : (
          <div className="waveform-bars" aria-hidden="true">
            {Array.from({ length: 16 }).map((_, idx) => (
              <span key={idx} className="waveform-bar" />
            ))}
          </div>
        )}

        {/* Levitating 3D Glass Microphone Orb */}
        <div className="hero-3d-mic-orb" aria-hidden="true">
          <span className="hero-3d-mic-halo" />
          <span className="hero-3d-mic-core">
            <Mic size={22} />
          </span>
        </div>

        {/* Floating Depth Language Chips */}
        <div className="hero-floating-langs" aria-hidden="true">
          {FLOATING_LANG_CHIPS.map((chip, idx) => (
            <span
              key={chip.code}
              className="hero-lang-chip"
              style={{ '--chip-delay': `${idx * 0.4}s` }}
            >
              <Globe size={11} />
              <strong>{chip.code}</strong> {chip.native}
            </span>
          ))}
        </div>
      </div>

      <div className="hero-visual-transcript">
        <div className="hero-visual-meta">
          <span>
            <Sparkles size={12} /> Detected: Multilingual Diarization
          </span>
          <span>Model: {modelLabel}</span>
        </div>
        <p>
          &ldquo;Speaker 1: Hello there, how are you? — Speaker 2: Hi, I am doing well, thanks.&rdquo;
        </p>
      </div>
    </div>
  );
}
