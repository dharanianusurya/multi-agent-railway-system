import React, { useRef, useState } from 'react'
import { ArrowRight, Bookmark, Clock3, Sparkles } from 'lucide-react'

const coachNames = { SL: 'Sleeper', '3AC': 'AC 3 Tier', CC: 'AC Chair Car' }
const berths = ['Lower', 'Middle', 'Upper', 'Side lower', 'Window', 'Aisle']
const openingTime = new Intl.DateTimeFormat('en-IN', {
  timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit',
})
const storageKey = 'berthwise.tatkal-plan'
const attemptKey = 'berthwise.tatkal-attempt'

function read(key) {
  try { return JSON.parse(localStorage.getItem(key) || 'null') }
  catch { return null }
}

function write(key, value) {
  try {
    if (value === null) localStorage.removeItem(key)
    else localStorage.setItem(key, JSON.stringify(value))
    return true
  } catch { return false }
}

function planBody(draft) {
  return {
    ...draft,
    passengers: Number(draft.passengers),
    max_total: Number(draft.max_total),
    preference: draft.preference || null,
  }
}

function describeAction(plan) {
  return plan.mode === 'confirm' ? 'Confirm with simulated payment' : 'Hold for 2 minutes'
}

function Summary({ plan, stations, money, dateLabel }) {
  return <dl className="plan-summary">
    <div><dt>Journey</dt><dd>{stations[plan.origin]} → {stations[plan.destination]} · {dateLabel(plan.day)}</dd></div>
    <div><dt>Group and budget</dt><dd>{plan.passengers} {plan.passengers === 1 ? 'passenger' : 'passengers'} · up to {money.format(plan.max_total)} total</dd></div>
    <div><dt>Class priority</dt><dd>{plan.classes.map(coach => coachNames[coach]).join(' → ')}</dd></div>
    <div><dt>Berths</dt><dd>{plan.preference ? plan.preference + (plan.allow_alternate_berths ? ' preferred, alternatives allowed' : ' only') : 'Any berth'}</dd></div>
    <div><dt>Action</dt><dd>{describeAction(plan)}{plan.allow_waitlist && ' · join waitlist if needed, with automatic confirmation on promotion'}</dd></div>
  </dl>
}

export function SmartPage({ session, initial, now, request, booked, money, dateLabel }) {
  const [draft, setDraft] = useState({
    origin: 'VSKP', destination: 'HYB', day: session.day, passengers: 1, max_total: '',
    classes: ['SL', '3AC', 'CC'], preference: '', allow_alternate_berths: false, allow_waitlist: false,
    mode: 'hold', ...initial,
  })
  const [saved, setSaved] = useState(() => read(storageKey))
  const [review, setReview] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState('')
  const [note, setNote] = useState('')
  const inFlight = useRef(false)
  const stations = session.stations
  const summaryProps = { stations, money, dateLabel }

  function update(key, value) {
    setDraft(previous => ({ ...previous, [key]: value }))
    setReview(null)
    setError('')
    setNote('')
  }

  function draftPlan() {
    const plan = planBody(draft)
    if (plan.origin === plan.destination) throw new Error('Choose two different stations.')
    if (!plan.classes.length) throw new Error('Choose at least one class.')
    if (plan.preference && plan.allow_waitlist && !plan.allow_alternate_berths) {
      throw new Error('Waitlist promotion can assign any berth. Allow alternate berths or turn off the waitlist.')
    }
    return plan
  }

  function save() {
    setError('')
    setNote('')
    try {
      const plan = draftPlan()
      const existing = [saved, read(attemptKey)].find(item => item &&
        JSON.stringify(planBody(item.plan)) === JSON.stringify(plan))
      const entry = { plan, key: existing?.key ?? crypto.randomUUID() }
      if (!write(storageKey, entry)) throw new Error('This browser could not save the plan.')
      setSaved(entry)
      setNote('Plan saved in this browser.')
    } catch (err) { setError(err.message) }
  }

  async function preview(event) {
    event.preventDefault()
    if (inFlight.current) return
    inFlight.current = true
    setBusy('preview')
    setError('')
    setReview(null)
    try {
      const plan = draftPlan()
      const availability = await request('/smart-booking/preview', { method: 'POST', body: plan })
      setReview({ plan, availability })
    } catch (err) { setError(err.message) }
    finally { inFlight.current = false; setBusy('') }
  }

  async function run(plan, savedKey) {
    if (inFlight.current) return
    inFlight.current = true
    setBusy('run')
    setError('')
    const previous = read(attemptKey)
    const samePlan = (entry) => entry && JSON.stringify(planBody(entry.plan)) === JSON.stringify(plan)
    const reusable = [saved, previous].find(samePlan)
    const key = savedKey ?? reusable?.key ?? crypto.randomUUID()
    write(attemptKey, { plan, key })
    try {
      const ticket = await request('/smart-booking', { method: 'POST', body: plan, key })
      write(attemptKey, null)
      booked(ticket)
    } catch (err) { setError(err.message) }
    finally { inFlight.current = false; setBusy('') }
  }

  return <main className="wrap subpage">
    <div className="section-label">TATKAL PREP</div>
    <h1>Smart Tatkal</h1>
    <p className="subpage-copy">Set your limits and let the assistant choose an eligible ticket when the simulated Tatkal window opens.</p>
    <div className="smart-grid">
      <section className="ticket-card smart-card">
        <h2><Sparkles size={20} /> Plan your booking</h2>
        <form onSubmit={preview}>
          <fieldset className="smart-fields" disabled={!!busy}>
            {['origin', 'destination'].map((key) => <label key={key}>{key === 'origin' ? 'From' : 'To'}
              <select value={draft[key]} onChange={e => update(key, e.target.value)} required>
                {Object.entries(stations).map(([code, name]) => <option key={code} value={code}>{name}</option>)}
              </select>
            </label>)}
            <label>Journey date<input type="date" value={draft.day} min={session.day} max={session.max_day}
              onChange={e => update('day', e.target.value)} required /></label>
            <label>Passengers<select value={draft.passengers} onChange={e => update('passengers', e.target.value)}>
              {[1, 2, 3, 4].map(number => <option key={number}>{number}</option>)}
            </select></label>
            <label>Maximum total fare (₹)<input type="number" min="1" max="100000" step="1" required
              placeholder="e.g. 2500" value={draft.max_total} onChange={e => update('max_total', e.target.value)} /></label>
            <label>Berth preference<select value={draft.preference ?? ''} onChange={e => update('preference', e.target.value)}>
              <option value="">Any berth</option>
              {berths.map(berth => <option key={berth}>{berth}</option>)}
            </select></label>
            <div className="smart-span">
              <strong>Allowed classes, in priority order</strong>
              <div className="class-buttons">{Object.entries(coachNames).map(([value, name]) =>
                <button className="secondary" type="button" key={value} aria-pressed={draft.classes.includes(value)}
                  onClick={() => update('classes', draft.classes.includes(value)
                    ? draft.classes.filter(code => code !== value) : [...draft.classes, value])}>{name}</button>)}</div>
              <p className="coach-note">{draft.classes.map(code => coachNames[code]).join(' → ') || 'Choose at least one class.'}</p>
            </div>
            {draft.preference && <label className="smart-check smart-span">
              <input type="checkbox" checked={draft.allow_alternate_berths} onChange={e => update('allow_alternate_berths', e.target.checked)} />
              Allow alternate berths if the preferred type is unavailable
            </label>}
            <label className="smart-check smart-span">
              <input type="checkbox" checked={draft.allow_waitlist} onChange={e => update('allow_waitlist', e.target.checked)} />
              Allow joining a waitlist with automatic confirmation when seats open
            </label>
            <label className="smart-span">When a match is found
              <select value={draft.mode} onChange={e => update('mode', e.target.value)}>
                <option value="hold">Hold for 2 minutes</option>
                <option value="confirm">Confirm with simulated payment</option>
              </select>
            </label>
          </fieldset>
          <div className="smart-actions">
            <button type="button" className="secondary" disabled={!!busy}
              onClick={e => { if (e.currentTarget.form.reportValidity()) save() }}><Bookmark size={16} /> Save plan</button>
            <button className="primary" disabled={!!busy}>{busy === 'preview' ? 'Checking…' : 'Review plan'} <ArrowRight size={16} /></button>
          </div>
        </form>
      </section>

      <div className="smart-side">
        {review && <section className="ticket-card smart-card" aria-label="Plan review">
          <h2>Review booking rules</h2>
          <Summary plan={review.plan} {...summaryProps} />
          {review.availability.options.length ? <ul className="smart-options">
            {review.availability.options.map(option => <li key={option.train + option.coach}>
              <div><strong>{option.name}</strong><span>{coachNames[option.coach]} · {money.format(option.total)} total</span></div>
              <span>{option.state === 'opens_later' ? (option.opens_at <= now ? 'Window open · refresh' : 'Opens ' + openingTime.format(option.opens_at * 1000) + ' IST')
                : option.state === 'available' ? (option.matches_preference ? 'Available' : 'Alternate berths')
                  : option.state === 'waitlist' ? 'Waitlist available' : 'Unavailable'}</span>
            </li>)}
          </ul> : <p className="coach-note">No upcoming departure fits this route, class, and budget.</p>}
          {review.availability.selection && <p className="coach-note">Current first choice is {review.availability.selection.name} · {coachNames[review.availability.selection.coach]}. Availability is checked again when you run the plan.</p>}
          <button className="primary" onClick={() => run(review.plan)} disabled={!!busy || !review.availability.selection}>
            {busy === 'run' ? 'Running…' : 'Approve and ' + (review.plan.mode === 'confirm' ? 'auto-confirm' : 'auto-hold')} <ArrowRight size={16} />
          </button>
        </section>}
        <section className="ticket-card smart-card">
          <h2><Bookmark size={19} /> Saved plan</h2>
          {saved ? <>
            <Summary plan={saved.plan} {...summaryProps} />
            <div className="smart-actions">
              <button className="secondary" disabled={!!busy} onClick={() => {
                setDraft(saved.plan); setReview(null); setError(''); setNote('')
              }}>Edit saved plan</button>
              <button className="primary" disabled={!!busy} onClick={() => run(saved.plan, saved.key)}>
                Run saved plan <ArrowRight size={16} />
              </button>
            </div>
          </> : <p className="coach-note">Save your route, budget, and fallbacks to run them later in this browser.</p>}
        </section>
        <div className="smart-windows"><Clock3 size={18} /><p>Simulated windows open one day before travel at <strong>10:00 IST for AC</strong> and <strong>11:00 IST for Sleeper</strong>. A saved plan runs when you click Run saved plan.</p></div>
      </div>
    </div>
    {error && <p className="smart-feedback error" role="alert">{error}</p>}
    {note && <p className="smart-feedback" role="status">{note}</p>}
  </main>
}
