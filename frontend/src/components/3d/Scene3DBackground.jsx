import { useEffect, useRef, useState } from 'react';

export default function Scene3DBackground() {
  const canvasRef = useRef(null);
  const [fallbackMode, setFallbackMode] = useState(false);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) {
      setFallbackMode(true);
      return undefined;
    }

    const prefersReduced =
      typeof window !== 'undefined' &&
      typeof window.matchMedia === 'function' &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const isJsdom = typeof navigator !== 'undefined' && /jsdom/i.test(navigator.userAgent || '');
    if (prefersReduced || isJsdom) {
      setFallbackMode(true);
      return undefined;
    }

    let ctx = null;
    try {
      ctx = canvas.getContext('2d');
    } catch {
      ctx = null;
    }
    if (!ctx) {
      setFallbackMode(true);
      return undefined;
    }

    let frameId = 0;
    let width = 0;
    let height = 0;

    const particles = Array.from({ length: 34 }, (_, idx) => ({
      x: (idx * 73) % 100,
      y: (idx * 41) % 100,
      z: 0.4 + ((idx * 17) % 10) * 0.12,
      speed: 0.08 + ((idx * 7) % 5) * 0.03,
      hue: idx % 2 === 0 ? '124, 58, 237' : '56, 189, 248',
    }));

    const resize = () => {
      if (!canvas) return;
      width = canvas.width = window.innerWidth;
      height = canvas.height = window.innerHeight;
    };
    resize();
    window.addEventListener('resize', resize);

    let t = 0;
    const renderFrame = () => {
      t += 0.014;
      ctx.clearRect(0, 0, width, height);

      // Subtle 3D perspective depth lines near lower horizon
      ctx.strokeStyle = 'rgba(99, 102, 241, 0.08)';
      ctx.lineWidth = 1;
      const horizonY = height * 0.62;
      for (let i = -6; i <= 6; i += 1) {
        ctx.beginPath();
        ctx.moveTo(width * 0.5 + i * 32, horizonY);
        ctx.lineTo(width * 0.5 + i * 210, height);
        ctx.stroke();
      }

      // Floating glowing acoustic particles
      for (const p of particles) {
        const px = ((p.x / 100) * width + Math.sin(t + p.y) * 18) % width;
        const py = ((p.y / 100) * height - (t * p.speed * 18) % height + height) % height;
        const radius = 1.4 + p.z * 1.4;
        ctx.beginPath();
        ctx.fillStyle = `rgba(${p.hue}, ${0.22 + p.z * 0.16})`;
        ctx.arc(px, py, radius, 0, Math.PI * 2);
        ctx.fill();
      }

      frameId = window.requestAnimationFrame(renderFrame);
    };

    frameId = window.requestAnimationFrame(renderFrame);
    return () => {
      window.cancelAnimationFrame(frameId);
      window.removeEventListener('resize', resize);
    };
  }, []);

  return (
    <div className={`scene-3d-backdrop ${fallbackMode ? 'css-fallback' : ''}`} aria-hidden="true">
      <div className="scene-3d-aurora scene-3d-aurora-violet" />
      <div className="scene-3d-aurora scene-3d-aurora-blue" />
      <div className="scene-3d-grid-floor" />
      {!fallbackMode && <canvas ref={canvasRef} className="scene-3d-canvas" />}
    </div>
  );
}
