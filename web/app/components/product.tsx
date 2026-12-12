"use client";

import { formatUtcMonthDay } from "../lib/format";
import { useId, useState, type ReactNode } from "react";

export function ProductHeader({ title, children }: { title: string; children?: ReactNode }) {
  return <header className="product-header">
    <h1 className="page-title">{title}</h1>
    {children && <dl className="product-stats">{children}</dl>}
  </header>;
}

export function Stat({ label, children }: { label: string; children: ReactNode }) {
  return <div><dt>{label}</dt><dd>{children}</dd></div>;
}

export function Guide({ label, children }: { label: string; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  return <>
    <button className="button-reset guide-trigger" aria-controls={id} aria-expanded={open} onClick={() => setOpen(!open)}>{label}</button>
    <div id={id} className="product-guide" hidden={!open}>{children}</div>
  </>;
}

export function ShareBar({ share }: { share: number | null | undefined }) {
  return <span aria-hidden="true" className="share-track">
    {share != null && <span style={{ width: `${Math.max(0, Math.min(1, share)) * 100}%` }} />}
  </span>;
}

export function ActivityTime({ value, previous }: { value?: string | null; previous?: string | null }) {
  if (!value) return <>n/a</>;
  const time = new Date(value);
  if (Number.isNaN(time.getTime())) return <>n/a</>;
  const day = time.toISOString().slice(0, 10);
  return <time dateTime={value} title={time.toUTCString()}>
    {previous?.slice(0, 10) !== day && <>{formatUtcMonthDay(value)} · </>}
    {time.toISOString().slice(11, 19)}<span className="mobile-control">&nbsp;UTC</span>
  </time>;
}
