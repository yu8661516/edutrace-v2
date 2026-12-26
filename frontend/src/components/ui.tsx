import type { ReactNode } from "react";
import { masteryColor, masteryLabel, fmtPct } from "../labels";

export function Card({
  title,
  subtitle,
  right,
  children,
  className = "",
}: {
  title?: ReactNode;
  subtitle?: ReactNode;
  right?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={`card ${className}`}>
      {(title || right) && (
        <div className="card-head">
          <div>
            {title && <h3 className="card-title">{title}</h3>}
            {subtitle && <div className="card-sub">{subtitle}</div>}
          </div>
          {right && <div className="card-right">{right}</div>}
        </div>
      )}
      <div className="card-body">{children}</div>
    </section>
  );
}

export function Loading({ text = "加载中…" }: { text?: string }) {
  return <div className="loading">{text}</div>;
}

export function ErrorBox({ error }: { error?: string | null }) {
  if (!error) return null;
  return <div className="error-box">⚠ {error}</div>;
}

export function Notice({ children, kind = "info" }: { children: ReactNode; kind?: "info" | "warn" | "ok" }) {
  return <div className={`notice notice-${kind}`}>{children}</div>;
}

export function MasteryBar({
  value,
  label,
  showValue = true,
  thin = false,
}: {
  value: number | null | undefined;
  label?: string;
  showValue?: boolean;
  thin?: boolean;
}) {
  const v = value === null || value === undefined ? null : Math.max(0, Math.min(1, value));
  const pct = v === null ? 0 : Math.round(v * 100);
  return (
    <div className="mbar-wrap" title={v === null ? "暂无证据" : `${masteryLabel(v)} · ${fmtPct(v, 1)}`}>
      {label && <span className="mbar-label">{label}</span>}
      <div className={`mbar ${thin ? "thin" : ""}`}>
        <div className="mbar-fill" style={{ width: `${pct}%`, background: masteryColor(v) }} />
      </div>
      {showValue && <span className="mbar-value" style={{ color: masteryColor(v) }}>{v === null ? "—" : v.toFixed(2)}</span>}
    </div>
  );
}

export function Pill({ children, tone = "slate" }: { children: ReactNode; tone?: string }) {
  return <span className={`pill pill-${tone}`}>{children}</span>;
}

export function Stat({ label, value, hint, tone = "" }: { label: string; value: ReactNode; hint?: ReactNode; tone?: string }) {
  return (
    <div className={`stat ${tone}`}>
      <div className="stat-label">{label}</div>
      <div className="stat-value">{value}</div>
      {hint && <div className="stat-hint">{hint}</div>}
    </div>
  );
}

export function Empty({ text }: { text: string }) {
  return <div className="empty">{text}</div>;
}

export function Tabs({
  tabs,
  active,
  onChange,
}: {
  tabs: { key: string; label: ReactNode }[];
  active: string;
  onChange: (key: string) => void;
}) {
  return (
    <div className="tabs">
      {tabs.map((t) => (
        <button key={t.key} className={`tab ${active === t.key ? "active" : ""}`} onClick={() => onChange(t.key)}>
          {t.label}
        </button>
      ))}
    </div>
  );
}
