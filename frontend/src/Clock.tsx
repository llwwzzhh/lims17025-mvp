import { useEffect, useMemo, useState } from 'react';
import './Clock.css';

type Zone = { id: string; city: string; region: string; timeZone: string };

const ZONES: Zone[] = [
  { id: 'local', city: 'Local time', region: 'Your device timezone', timeZone: Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC' },
  { id: 'new-york', city: 'New York', region: 'United States', timeZone: 'America/New_York' },
  { id: 'london', city: 'London', region: 'United Kingdom', timeZone: 'Europe/London' },
  { id: 'tokyo', city: 'Tokyo', region: 'Japan', timeZone: 'Asia/Tokyo' },
  { id: 'sydney', city: 'Sydney', region: 'Australia', timeZone: 'Australia/Sydney' },
  { id: 'paris', city: 'Paris', region: 'France', timeZone: 'Europe/Paris' },
  { id: 'singapore', city: 'Singapore', region: 'Singapore', timeZone: 'Asia/Singapore' },
  { id: 'los-angeles', city: 'Los Angeles', region: 'United States', timeZone: 'America/Los_Angeles' },
  { id: 'dubai', city: 'Dubai', region: 'United Arab Emirates', timeZone: 'Asia/Dubai' },
];

const DEFAULT_ZONES = ['local', 'new-york', 'london', 'tokyo'];

function formatTime(date: Date, timeZone: string, hour12: boolean) {
  return new Intl.DateTimeFormat(undefined, {
    timeZone,
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12,
  }).format(date);
}

function formatDate(date: Date, timeZone: string) {
  return new Intl.DateTimeFormat(undefined, {
    timeZone,
    weekday: 'long',
    month: 'long',
    day: 'numeric',
    year: 'numeric',
  }).format(date);
}

function getUtcOffset(date: Date, timeZone: string) {
  const parts = new Intl.DateTimeFormat('en', {
    timeZone,
    timeZoneName: 'shortOffset',
  }).formatToParts(date);
  return parts.find((part) => part.type === 'timeZoneName')?.value ?? 'UTC';
}

function DigitalClock({ zone, now, hour12, onRemove }: { zone: Zone; now: Date; hour12: boolean; onRemove?: () => void }) {
  const isDaytime = Number(new Intl.DateTimeFormat('en', { timeZone: zone.timeZone, hour: 'numeric', hour12: false }).format(now)) >= 6
    && Number(new Intl.DateTimeFormat('en', { timeZone: zone.timeZone, hour: 'numeric', hour12: false }).format(now)) < 18;

  return (
    <article className="clock-card">
      <div className="clock-card-top">
        <div className="city-icon" aria-hidden="true">{isDaytime ? '☀' : '☾'}</div>
        {onRemove && <button className="remove-zone" onClick={onRemove} aria-label={`Remove ${zone.city}`} title="Remove clock">×</button>}
      </div>
      <div className="city-heading">
        <div><h2>{zone.city}</h2><p>{zone.region}</p></div>
        <span className="utc-offset">{getUtcOffset(now, zone.timeZone)}</span>
      </div>
      <time className="digital-time" dateTime={now.toISOString()}>{formatTime(now, zone.timeZone, hour12)}</time>
      <div className="clock-card-bottom"><span>{formatDate(now, zone.timeZone)}</span><span className="zone-name">{zone.timeZone}</span></div>
    </article>
  );
}

export default function Clock() {
  const [now, setNow] = useState(() => new Date());
  const [selectedIds, setSelectedIds] = useState<string[]>(DEFAULT_ZONES);
  const [hour12, setHour12] = useState(false);
  const [pendingZone, setPendingZone] = useState('');

  useEffect(() => {
    const timer = window.setInterval(() => setNow(new Date()), 1000);
    return () => window.clearInterval(timer);
  }, []);

  const selectedZones = useMemo(
    () => selectedIds.map((id) => ZONES.find((zone) => zone.id === id)).filter((zone): zone is Zone => Boolean(zone)),
    [selectedIds],
  );
  const availableZones = ZONES.filter((zone) => !selectedIds.includes(zone.id));

  function addZone(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!pendingZone || selectedIds.includes(pendingZone)) return;
    setSelectedIds((ids) => [...ids, pendingZone]);
    setPendingZone('');
  }

  function removeZone(id: string) {
    setSelectedIds((ids) => ids.filter((zoneId) => zoneId !== id));
  }

  return (
    <main className="clock-page">
      <div className="clock-shell">
        <header className="clock-header">
          <a className="clock-brand" href="/clock" aria-label="World clocks home"><span className="brand-symbol">◷</span><span>WORLD<span className="brand-light">CLOCKS</span></span></a>
          <div className="header-meta"><span className="live-dot" /> LIVE · SYNCHRONIZED TO YOUR DEVICE</div>
        </header>

        <section className="clock-intro" aria-labelledby="clock-title">
          <p className="clock-eyebrow">A LITTLE CLOSER, EVERYWHERE</p>
          <h1 id="clock-title">Time, around the world<span>.</span></h1>
          <p className="clock-subtitle">Keep the moments that matter in view.</p>
          <div className="current-date">{new Intl.DateTimeFormat(undefined, { weekday: 'long', month: 'long', day: 'numeric', year: 'numeric' }).format(now)}</div>
        </section>

        <section className="clock-toolbar" aria-label="Clock settings">
          <form className="add-zone-form" onSubmit={addZone}>
            <label className="visually-hidden" htmlFor="zone-select">Choose a city to add</label>
            <select id="zone-select" value={pendingZone} onChange={(event) => setPendingZone(event.target.value)} disabled={availableZones.length === 0}>
              <option value="">Add a city…</option>
              {availableZones.map((zone) => <option key={zone.id} value={zone.id}>{zone.city} · {zone.region}</option>)}
            </select>
            <button type="submit" disabled={!pendingZone}>＋ Add clock</button>
          </form>
          <button className="format-toggle" onClick={() => setHour12((value) => !value)} aria-label={`Switch to ${hour12 ? '24-hour' : '12-hour'} time`}>
            <span className={hour12 ? 'toggle-option selected' : 'toggle-option'}>12H</span>
            <span className={!hour12 ? 'toggle-option selected' : 'toggle-option'}>24H</span>
          </button>
        </section>

        {selectedZones.length > 0 ? (
          <section className="clock-grid" aria-label="World clocks">
            {selectedZones.map((zone) => <DigitalClock key={zone.id} zone={zone} now={now} hour12={hour12} onRemove={zone.id === 'local' ? undefined : () => removeZone(zone.id)} />)}
          </section>
        ) : (
          <div className="clock-empty"><span aria-hidden="true">◷</span><p>All clocks removed. Add a city to get started.</p></div>
        )}

        <footer className="clock-footer"><span>Time zones adjust automatically for daylight saving time.</span><span>{selectedZones.length} {selectedZones.length === 1 ? 'clock' : 'clocks'} · Your time, at a glance</span></footer>
      </div>
    </main>
  );
}
