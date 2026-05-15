/* App shell: sidebar + canvas + drawer + walkthrough + tweaks */

const { useState, useEffect, useMemo, useRef, useCallback } = React;

const FLOWS = [...window.FLOWS_A, ...window.FLOWS_B];

/* ── helpers ───────────────────────────────────────────────────────────── */

function portPoint(n, port) {
  switch (port) {
    case "top":    return { x: n.x + n.w / 2, y: n.y };
    case "bottom": return { x: n.x + n.w / 2, y: n.y + n.h };
    case "left":   return { x: n.x,            y: n.y + n.h / 2 };
    case "right":  return { x: n.x + n.w,      y: n.y + n.h / 2 };
    default:       return { x: n.x + n.w / 2, y: n.y + n.h / 2 };
  }
}

function buildPath(edge, nodeMap) {
  const from = nodeMap[edge.from];
  const to = nodeMap[edge.to];
  if (!from || !to) return "";
  const fromPort = edge.fromPort || "bottom";
  const toPort = edge.toPort || "top";
  const fp = portPoint(from, fromPort);
  const tp = portPoint(to, toPort);

  const pts = [fp];
  if (edge.via && edge.via.length) {
    edge.via.forEach((v) => pts.push(v));
  } else {
    // Default orthogonal routing based on port directions
    if (fromPort === "bottom" && toPort === "top") {
      const midY = (fp.y + tp.y) / 2;
      pts.push({ x: fp.x, y: midY });
      pts.push({ x: tp.x, y: midY });
    } else if (fromPort === "top" && toPort === "bottom") {
      const midY = (fp.y + tp.y) / 2;
      pts.push({ x: fp.x, y: midY });
      pts.push({ x: tp.x, y: midY });
    } else if (fromPort === "right" && toPort === "left") {
      const midX = (fp.x + tp.x) / 2;
      pts.push({ x: midX, y: fp.y });
      pts.push({ x: midX, y: tp.y });
    } else if (fromPort === "left" && toPort === "right") {
      const midX = (fp.x + tp.x) / 2;
      pts.push({ x: midX, y: fp.y });
      pts.push({ x: midX, y: tp.y });
    } else if (fromPort === "right" && toPort === "top") {
      pts.push({ x: tp.x, y: fp.y });
    } else if (fromPort === "right" && toPort === "bottom") {
      pts.push({ x: tp.x, y: fp.y });
    } else if (fromPort === "bottom" && toPort === "left") {
      pts.push({ x: fp.x, y: tp.y });
    } else if (fromPort === "bottom" && toPort === "right") {
      pts.push({ x: fp.x, y: tp.y });
    } else if (fromPort === "top" && toPort === "right") {
      pts.push({ x: fp.x, y: tp.y });
    } else if (fromPort === "left" && toPort === "bottom") {
      pts.push({ x: tp.x, y: fp.y });
    }
  }
  pts.push(tp);

  // Round corners by inserting small bezier joints at each interior vertex
  const r = 8;
  let d = `M ${pts[0].x} ${pts[0].y}`;
  for (let i = 1; i < pts.length - 1; i++) {
    const prev = pts[i - 1];
    const cur = pts[i];
    const next = pts[i + 1];
    const v1 = { x: cur.x - prev.x, y: cur.y - prev.y };
    const v2 = { x: next.x - cur.x, y: next.y - cur.y };
    const l1 = Math.hypot(v1.x, v1.y) || 1;
    const l2 = Math.hypot(v2.x, v2.y) || 1;
    const rr = Math.min(r, l1 / 2, l2 / 2);
    const p1 = { x: cur.x - (v1.x / l1) * rr, y: cur.y - (v1.y / l1) * rr };
    const p2 = { x: cur.x + (v2.x / l2) * rr, y: cur.y + (v2.y / l2) * rr };
    d += ` L ${p1.x} ${p1.y} Q ${cur.x} ${cur.y} ${p2.x} ${p2.y}`;
  }
  const last = pts[pts.length - 1];
  d += ` L ${last.x} ${last.y}`;
  return d;
}

function labelPosition(edge, nodeMap) {
  const from = nodeMap[edge.from];
  const to = nodeMap[edge.to];
  if (!from || !to) return { x: 0, y: 0 };
  if (edge.via && edge.via.length) {
    const mid = edge.via[0];
    return { x: mid.x, y: mid.y };
  }
  const fp = portPoint(from, edge.fromPort || "bottom");
  const tp = portPoint(to, edge.toPort || "top");
  return { x: (fp.x + tp.x) / 2, y: (fp.y + tp.y) / 2 };
}

/* ── Node ──────────────────────────────────────────────────────────────── */

function NodeCard({ n, active, dim, onClick, density }) {
  const pad = density === "compact" ? 8 : 12;
  return (
    <div
      className={`node node-${n.type} ${active ? "is-active" : ""} ${dim ? "is-dim" : ""}`}
      style={{ left: n.x, top: n.y, width: n.w, height: n.h, padding: pad }}
      onClick={onClick}
    >
      <div className="node-row">
        <span className="node-kind">{kindLabel(n.type)}</span>
        {n.module && <span className="node-mod">{n.module}</span>}
      </div>
      <div className="node-title">{n.title}</div>
      {n.sub && <div className="node-sub">{n.sub}</div>}
    </div>
  );
}

function kindLabel(t) {
  switch (t) {
    case "event": return "● event";
    case "process": return "▭ process";
    case "decision": return "◆ decision";
    case "data": return "▤ i/o";
    case "external": return "↗ external";
    case "error": return "✕ recovery";
    case "terminal": return "■ terminal";
    default: return t;
  }
}

/* ── Canvas ────────────────────────────────────────────────────────────── */

function FlowCanvas({ flow, activeNode, onNodeClick, walkIdx, density }) {
  const nodeMap = useMemo(() => {
    const m = {};
    flow.nodes.forEach((n) => (m[n.id] = n));
    return m;
  }, [flow]);

  const walkSet = useMemo(() => {
    if (walkIdx < 0) return null;
    return new Set(flow.happyPath.slice(0, walkIdx + 1));
  }, [flow, walkIdx]);

  const activeEdge = useMemo(() => {
    if (walkIdx <= 0) return null;
    const from = flow.happyPath[walkIdx - 1];
    const to = flow.happyPath[walkIdx];
    return `${from}->${to}`;
  }, [flow, walkIdx]);

  return (
    <div className="canvas-wrap">
      <div className="canvas" style={{ width: flow.canvas.w, height: flow.canvas.h }}>
        <svg className="edges" width={flow.canvas.w} height={flow.canvas.h}>
          <defs>
            <marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
              <path d="M 0 0 L 10 5 L 0 10 z" fill="var(--edge)" />
            </marker>
            <marker id="arr-alt" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
              <path d="M 0 0 L 10 5 L 0 10 z" fill="var(--warn)" />
            </marker>
            <marker id="arr-err" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
              <path d="M 0 0 L 10 5 L 0 10 z" fill="var(--sell)" />
            </marker>
            <marker id="arr-loop" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
              <path d="M 0 0 L 10 5 L 0 10 z" fill="var(--loop)" />
            </marker>
            <marker id="arr-hot" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
              <path d="M 0 0 L 10 5 L 0 10 z" fill="var(--accent)" />
            </marker>
          </defs>
          {flow.edges.map((e, i) => {
            const d = buildPath(e, nodeMap);
            const k = e.kind || "happy";
            const key = `${e.from}->${e.to}`;
            const hot = activeEdge === key;
            const markerId = hot ? "arr-hot" :
              k === "alt" ? "arr-alt" : k === "error" ? "arr-err" : k === "loop" ? "arr-loop" : "arr";
            return (
              <path
                key={i}
                d={d}
                className={`edge edge-${k} ${hot ? "is-hot" : ""}`}
                markerEnd={`url(#${markerId})`}
              />
            );
          })}
          {flow.edges.map((e, i) => {
            if (!e.label) return null;
            const p = labelPosition(e, nodeMap);
            return (
              <g key={`l${i}`} transform={`translate(${p.x} ${p.y})`}>
                <rect x={-(e.label.length * 3.5 + 6)} y={-9} width={e.label.length * 7 + 12} height={18} rx={4}
                  className={`edge-label-bg edge-label-bg-${e.kind || "happy"}`} />
                <text className={`edge-label edge-label-${e.kind || "happy"}`} textAnchor="middle" dy={4}>{e.label}</text>
              </g>
            );
          })}
        </svg>
        {flow.nodes.map((n) => {
          const active = (activeNode && activeNode.id === n.id) || (walkSet && walkSet.has(n.id));
          const dim = walkSet && !walkSet.has(n.id);
          return (
            <NodeCard
              key={n.id}
              n={n}
              active={active}
              dim={dim}
              density={density}
              onClick={() => onNodeClick(n)}
            />
          );
        })}
      </div>
    </div>
  );
}

/* ── Drawer ────────────────────────────────────────────────────────────── */

function NodeDrawer({ node, onClose }) {
  if (!node) return null;
  return (
    <aside className="drawer">
      <header className="drawer-head">
        <div className="drawer-kind">{kindLabel(node.type)}</div>
        <button className="x" onClick={onClose} aria-label="close">×</button>
      </header>
      <h3 className="drawer-title">{node.title}</h3>
      {node.sub && <div className="drawer-sub">{node.sub}</div>}
      {node.module && (
        <div className="drawer-mod">
          <span className="lbl">module</span>
          <span className="val">{node.module}</span>
        </div>
      )}
      {node.body && <p className="drawer-body">{node.body}</p>}
      {node.code && (
        <pre className="drawer-code"><code>{node.code}</code></pre>
      )}
    </aside>
  );
}

/* ── Sidebar ───────────────────────────────────────────────────────────── */

function Sidebar({ flowId, onSelect }) {
  return (
    <nav className="side">
      <div className="side-head">
        <div className="brand">
          <div className="brand-mark">ST</div>
          <div>
            <div className="brand-title">Strategy Trader</div>
            <div className="brand-sub">process-flow docs · v0.9 · paper</div>
          </div>
        </div>
      </div>
      <div className="side-section">flows</div>
      <ul className="side-list">
        {FLOWS.map((f) => (
          <li key={f.id}>
            <button
              className={`side-item ${flowId === f.id ? "is-active" : ""}`}
              onClick={() => onSelect(f.id)}
            >
              <span className="side-num">{String(f.index).padStart(2, "0")}</span>
              <span className="side-name">{f.title}</span>
              <span className="side-mod">{f.module}</span>
            </button>
          </li>
        ))}
      </ul>
      <div className="side-section">go / no-go · fri may 16 2026</div>
      <ul className="thresh">
        <li><span className="lbl">win rate</span><span className="val">&gt; 40%</span></li>
        <li><span className="lbl">implied R:R</span><span className="val">&gt; 1.5 : 1</span></li>
        <li><span className="lbl">max drawdown</span><span className="val">&lt; 5%</span></li>
        <li><span className="lbl">total return</span><span className="val">&gt; 0%</span></li>
      </ul>
    </nav>
  );
}

/* ── Header / walkthrough ──────────────────────────────────────────────── */

function FlowHeader({ flow, walking, walkIdx, onPlay, onPause, onReset, onStep }) {
  const pathLen = flow.happyPath.length;
  return (
    <header className="topbar">
      <div className="topbar-l">
        <div className="crumb">
          <span className="crumb-step">{String(flow.index).padStart(2, "0")} / 09</span>
          <span className="crumb-sep">·</span>
          <span className="crumb-mod">{flow.module}</span>
        </div>
        <h2 className="flow-title">{flow.title}</h2>
        <p className="flow-one">{flow.oneLiner}</p>
      </div>
      <div className="topbar-r">
        <div className="walk">
          <div className="walk-label">walkthrough</div>
          <div className="walk-controls">
            <button onClick={onReset} title="reset">⟲</button>
            <button onClick={onStep} title="step">⤼</button>
            <button onClick={walking ? onPause : onPlay} className="walk-play" title={walking ? "pause" : "play"}>
              {walking ? "❚❚" : "▶"}
            </button>
            <span className="walk-counter">
              {walkIdx < 0 ? "—" : `${walkIdx + 1}`}<span className="dim">/{pathLen}</span>
            </span>
          </div>
        </div>
      </div>
    </header>
  );
}

/* ── Invariants strip ──────────────────────────────────────────────────── */

function Invariants({ flow }) {
  return (
    <div className="invariants">
      <div className="inv-label">invariants</div>
      <ul>
        {flow.invariants.map((t, i) => <li key={i}><span className="bullet">›</span>{t}</li>)}
      </ul>
    </div>
  );
}

/* ── Tweaks ────────────────────────────────────────────────────────────── */

const TWEAK_DEFAULTS = /*EDITMODE-BEGIN*/{
  "theme": "dark",
  "density": "comfortable",
  "walkSpeed": 900,
  "showErrorPaths": true,
  "accent": "green"
}/*EDITMODE-END*/;

const ACCENT_SWATCHES = {
  green: "#6ee7a3",
  blue:  "#7cc6f0",
  amber: "#f0c674",
  mauve: "#c39bd3",
};

function TweaksUI({ t, setTweak }) {
  return (
    <window.TweaksPanel title="Tweaks">
      <window.TweakSection label="Theme">
        <window.TweakRadio label="Mode" value={t.theme}
          options={["dark", "light"]}
          onChange={(v) => setTweak("theme", v)} />
        <window.TweakColor label="Accent"
          value={ACCENT_SWATCHES[t.accent]}
          options={Object.values(ACCENT_SWATCHES)}
          onChange={(v) => {
            const name = Object.keys(ACCENT_SWATCHES).find((k) => ACCENT_SWATCHES[k] === v) || "green";
            setTweak("accent", name);
          }} />
      </window.TweakSection>
      <window.TweakSection label="Layout">
        <window.TweakRadio label="Density" value={t.density}
          options={["compact", "comfortable"]}
          onChange={(v) => setTweak("density", v)} />
      </window.TweakSection>
      <window.TweakSection label="Walkthrough">
        <window.TweakSlider label="Speed" min={300} max={2000} step={100}
          value={t.walkSpeed} unit="ms"
          onChange={(v) => setTweak("walkSpeed", v)} />
        <window.TweakToggle label="Show alt / error paths"
          value={t.showErrorPaths}
          onChange={(v) => setTweak("showErrorPaths", v)} />
      </window.TweakSection>
    </window.TweaksPanel>
  );
}

/* ── App ───────────────────────────────────────────────────────────────── */

function App() {
  const [flowId, setFlowId] = useState(FLOWS[0].id);
  const [activeNode, setActive] = useState(null);
  const [walkIdx, setWalkIdx] = useState(-1);
  const [walking, setWalking] = useState(false);
  const [tweaks, setTweak] = window.useTweaks(TWEAK_DEFAULTS);

  const flow = useMemo(() => FLOWS.find((f) => f.id === flowId), [flowId]);

  useEffect(() => {
    setActive(null);
    setWalkIdx(-1);
    setWalking(false);
  }, [flowId]);

  useEffect(() => {
    if (!walking) return;
    const t = setTimeout(() => {
      setWalkIdx((i) => {
        const next = i + 1;
        if (next >= flow.happyPath.length) {
          setWalking(false);
          return i;
        }
        return next;
      });
    }, tweaks.walkSpeed);
    return () => clearTimeout(t);
  }, [walking, walkIdx, flow, tweaks.walkSpeed]);

  const onPlay = () => {
    if (walkIdx >= flow.happyPath.length - 1) setWalkIdx(-1);
    setWalking(true);
  };
  const onPause = () => setWalking(false);
  const onReset = () => { setWalking(false); setWalkIdx(-1); };
  const onStep = () => {
    setWalking(false);
    setWalkIdx((i) => Math.min(i + 1, flow.happyPath.length - 1));
  };

  return (
    <div className={`app theme-${tweaks.theme} accent-${tweaks.accent} ${tweaks.showErrorPaths ? "" : "hide-alt"}`}>
      <Sidebar flowId={flowId} onSelect={setFlowId} />
      <main className="main">
        <FlowHeader
          flow={flow}
          walking={walking} walkIdx={walkIdx}
          onPlay={onPlay} onPause={onPause} onReset={onReset} onStep={onStep}
        />
        <Invariants flow={flow} />
        <FlowCanvas
          flow={flow}
          activeNode={activeNode}
          onNodeClick={(n) => setActive(n)}
          walkIdx={walkIdx}
          density={tweaks.density}
        />
      </main>
      <NodeDrawer node={activeNode} onClose={() => setActive(null)} />
      <TweaksUI t={tweaks} setTweak={setTweak} />
      <div className="legend">
        <span><i className="dot dot-happy" /> happy path</span>
        <span><i className="dot dot-alt" /> alt branch</span>
        <span><i className="dot dot-error" /> error / recovery</span>
        <span><i className="dot dot-loop" /> loop-back</span>
      </div>
    </div>
  );
}

ReactDOM.createRoot(document.getElementById("root")).render(<App />);
