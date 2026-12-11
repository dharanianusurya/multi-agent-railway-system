import React, { useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import {
  ArrowDownUp, ArrowLeft, ArrowRight, ArrowRightLeft, ArrowUpRight, CalendarDays,
  Check, ChevronDown, Clock3, FlaskConical, MapPin, Send, ShieldCheck, Sparkles,
  Ticket, TrainFront, UsersRound, X,
} from 'lucide-react'
import { SmartPlan } from './smart'
import './style.css'

const money = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 })
const dateLabel = (day) => day ? new Date(day + 'T12:00:00').toLocaleDateString('en-IN', {
  day: 'numeric', month: 'short', year: 'numeric',
}) : ''
const initialQuery = { origin: 'VSKP', destination: 'HYB', day: '', passengers: 1, preference: '' }
const searchPath = (query) => '/search?' + new URLSearchParams(
  Object.entries(query).filter(([key, value]) => key !== 'replaces' && value)
)
const routes = [
  { origin: 'VSKP', destination: 'HYB', start: 'Visakhapatnam', end: 'Hyderabad', fare: 450 },
  { origin: 'NDLS', destination: 'MMCT', start: 'New Delhi', end: 'Mumbai', fare: 2450 },
  { origin: 'MAS', destination: 'SBC', start: 'Chennai', end: 'Bengaluru', fare: 1050 },
]

async function api(path, { method = 'GET', body, key, signal } = {}) {
  const response = await fetch('/api' + path, {
    method, signal, credentials: 'same-origin',
    headers: { ...(body ? { 'Content-Type': 'application/json' } : {}), ...(key ? { 'Idempotency-Key': key } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  })
  const result = await response.json()
  if (!response.ok) {
    const detail = typeof result.detail === 'string' ? result.detail : result.detail?.[0]?.msg
    throw new Error(detail?.replace(/^Value error, /, '') || 'Check the selection and try again.')
  }
  return result
}

function Logo() {
  return <span className="logo"><span className="logo-mark"><TrainFront size={20} strokeWidth={1.85} /></span>Berthwise<span className="logo-period">.</span></span>
}

function Header({ page, navigate, openAssistant, ticketCount }) {
  return <header className="site-header"><div className="wrap header-inner">
    <button className="brand-button" aria-label="Berthwise home" onClick={() => navigate('search')}><Logo /></button>
    <nav aria-label="Main navigation">
      <button className={page === 'search' ? 'navigation active' : 'navigation'} onClick={() => navigate('search')} aria-current={page === 'search' ? 'page' : undefined}>Find trains</button>
      <button className={page === 'tickets' ? 'navigation active' : 'navigation'} onClick={() => navigate('tickets')} aria-current={page === 'tickets' ? 'page' : undefined}><Ticket size={16} /> My tickets {ticketCount > 0 && <span className="nav-count">{ticketCount}</span>}</button>
      <button className={page === 'lab' ? 'navigation active' : 'navigation'} onClick={() => navigate('lab')} aria-current={page === 'lab' ? 'page' : undefined}><FlaskConical size={16} /> Tatkal Lab</button>
    </nav>
    <button className="assistant-toggle" onClick={openAssistant}><Sparkles size={16} /> <span>Ask assistant</span></button>
  </div></header>
}

function SearchForm({ query, setQuery, session, submit, busy }) {
  const update = (name, value) => setQuery({ ...query, [name]: value })
  return <form className="search-form" onSubmit={event => { event.preventDefault(); submit(query) }}>
    <div className="search-fields">
      <label className="field station-field"><MapPin size={18} /><span><span className="field-label">From</span>
        <select required value={query.origin} onChange={e => update('origin', e.target.value)} aria-label="Origin station">
          {Object.entries(session?.stations ?? { VSKP: 'Visakhapatnam' }).map(([code, name]) => <option key={code} value={code}>{name}</option>)}
        </select>
      </span><ChevronDown size={14} className="chevron" /></label>
      <button type="button" className="swap" aria-label="Swap origin and destination" onClick={() => setQuery({ ...query, origin: query.destination, destination: query.origin })}><ArrowRightLeft size={17} /></button>
      <label className="field station-field"><MapPin size={18} /><span><span className="field-label">To</span>
        <select required value={query.destination} onChange={e => update('destination', e.target.value)} aria-label="Destination station">
          {Object.entries(session?.stations ?? { HYB: 'Hyderabad' }).map(([code, name]) => <option key={code} value={code}>{name}</option>)}
        </select>
      </span><ChevronDown size={14} className="chevron" /></label>
      <label className="field"><CalendarDays size={18} /><span><span className="field-label">Journey date</span>
        <input required type="date" aria-label="Journey date" value={query.day} min={session?.day} max={session?.max_day} onChange={e => update('day', e.target.value)} />
      </span></label>
      <label className="field travelers"><UsersRound size={18} /><span><span className="field-label">Passengers</span>
        <select aria-label="Passengers" value={query.passengers} disabled={Boolean(query.replaces)} onChange={e => update('passengers', Number(e.target.value))}>
          {[1, 2, 3, 4].map(number => <option key={number} value={number}>{number} {number === 1 ? 'adult' : 'adults'}</option>)}
        </select>
      </span><ChevronDown size={14} className="chevron" /></label>
    </div>
    <button className="primary search-button" disabled={busy || !session} type="submit">{busy ? 'Searching…' : 'Search trains'}<ArrowRight size={19} /></button>
  </form>
}

function SearchPage({ query, setQuery, session, search, busy, result, select, openAssistant, cancelReplacement, resultRef }) {
  return <main>
    <section className="hero">
      <div className="wrap hero-content">
        <div className="hero-copy">
          <div className="eyebrow"><span /> TATKAL BOOKING SIMULATOR</div>
          <h1>Find your berth.<br /><em>Take the scenic route.</em></h1>
          <p>Search Indian railway routes, explore live simulated availability, and plan your trip with a little help from AI.</p>
        </div>
      </div>
    </section>
    <div className="wrap search-area">
      {query.replaces && <div className="replacement-banner"><span>Finding a replacement for <strong>{query.replaces}</strong>. Your original ticket remains valid.</span><button onClick={cancelReplacement}>Cancel search</button></div>}
      <SearchForm query={query} setQuery={setQuery} session={session} submit={search} busy={busy} />
      {query.preference && <div className="preference-tag">Berth preference: {query.preference}<button aria-label="Clear berth preference" onClick={() => setQuery({ ...query, preference: '' })}><X size={14} /></button></div>}
      <div ref={resultRef} tabIndex={-1} className="search-results-anchor">
        {result && <Results result={result} select={select} />}
      </div>
      <section className="routes-section">
        <div className="section-top"><div><div className="section-label">EXPLORE THE NETWORK</div><h2>Popular routes</h2></div><span className="section-note">6 trains across 5 corridors</span></div>
        <div className="route-grid">
          {routes.map((route, index) => <button className="route-card" key={route.origin + route.destination}
            onClick={() => { const next = { ...query, origin: route.origin, destination: route.destination }; setQuery(next); search(next) }}>
            <div className="route-top"><div className={'route-icon route-icon-' + index}><TrainFront size={21} /></div><ArrowUpRight size={19} /></div>
            <div className="route-names">{route.start}<ArrowRight size={16} />{route.end}</div>
            <div className="route-bottom"><span>{route.origin} <span>→</span> {route.destination}</span><span>from <strong>{money.format(route.fare)}</strong></span></div>
          </button>)}
        </div>
      </section>
      <section className="assistant-banner">
        <span className="banner-icon"><Sparkles size={23} /></span>
        <div><h2>Need help finding a berth?</h2><p>Tell the assistant where you’re going and what seats you’d like.</p></div>
        <button className="secondary" onClick={openAssistant}>Open assistant <ArrowRight size={17} /></button>
      </section>
    </div>
  </main>
}

function Results({ result, select }) {
  const { options, query } = result
  return <section className="results" aria-label="Train search results">
    <div className="section-top"><div><div className="section-label">{dateLabel(query.day)} · {query.passengers} {query.passengers === 1 ? 'PASSENGER' : 'PASSENGERS'}</div>
      <h2>{options.length ? `${options.length} matching ${options.length === 1 ? 'train' : 'trains'}` : 'No direct trains'}</h2></div></div>
    {!options.length && <p className="empty-note">Try another route. This simulator runs a limited railway network.</p>}
    {options.map(train => <article className="train-card" key={train.train}>
      <div className="train-overview">
        <div className="train-name"><span className="route-icon"><TrainFront size={20} /></span><div><h3>{train.name}</h3><span>#{train.train}</span></div></div>
        <div className="train-schedule"><div><strong>{train.departure}</strong><span>{train.origin}</span></div><span className="schedule-line"><ArrowRight size={16} /></span>
          <div><strong>{train.arrival}{train.next_day && <sup>+1</sup>}</strong><span>{train.destination}</span></div></div>
      </div>
      <div className="coach-grid">{train.classes.map(coach => <div className="coach" key={coach.code}>
        <div className="coach-top"><strong>{coach.name}</strong><span>{money.format(coach.fare)} <small>/ adult</small></span></div>
        <p className={coach.bookable ? 'availability' : 'availability waiting'}>{coach.bookable ? `${coach.available} seats available` : coach.waitlist ? `${coach.waitlist} bookings in queue` : 'Waitlist available'}</p>
        {query.preference && coach.bookable && !coach.preference_met && <p className="coach-note">Alternative berths available</p>}
        <details className="seat-map"><summary>Seat map</summary>
          <div className="map-legend" aria-label="Seat map legend"><span>Available</span><span>Held</span><span>Confirmed</span></div>
          <div className="seat-grid">{coach.seat_map.map(seat =>
            <span key={seat.number} className={`seat seat-${seat.status.toLowerCase()}`}
              title={`Seat ${seat.number} · ${seat.berth} · ${seat.status.toLowerCase()}`}
              aria-label={`Seat ${seat.number}, ${seat.berth}, ${seat.status.toLowerCase()}`}>{seat.number}</span>
          )}</div>
        </details>
        <button className="secondary" disabled={(query.replaces && !coach.bookable) || coach.waitlist >= 15}
          onClick={() => select({ train, coach, query, key: crypto.randomUUID() })}>
          {coach.bookable ? 'Review seats' : coach.waitlist >= 15 ? 'Waitlist full' : 'Review waitlist'} <ArrowRight size={15} />
        </button>
      </div>)}</div>
    </article>)}
  </section>
}

function ticketStatus(ticket) {
  return { HELD: 'Held', CONFIRMED: 'Confirmed', WAITLISTED: `Waitlist · #${ticket.position}`, CANCELLED: 'Cancelled', EXPIRED: 'Expired', REBOOKED: 'Rebooked' }[ticket.status]
}

function countdown(expires, now) {
  const seconds = Math.max(0, Math.ceil(expires - now))
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`
}

function TicketCard({ ticket, now, action }) {
  const promoted = ticket.events.some(event => event.type === 'WAITLIST_PROMOTED')
  return <article className="ticket-card">
    <div className="ticket-heading"><span className="route-icon"><Ticket size={21} /></span><div><h3>{ticket.train_name}</h3><span className="mono">{ticket.pnr}</span></div><span className={`status status-${ticket.status.toLowerCase()}`}>{ticketStatus(ticket)}</span></div>
    <div className="ticket-details"><span><CalendarDays size={16} />{dateLabel(ticket.day)}</span><span><UsersRound size={16} />{ticket.passengers} · {ticket.coach}</span><strong>{money.format(ticket.fare)}</strong></div>
    {ticket.seats.length > 0 && <div className="seat-chips">{ticket.seats.map(seat => <span key={seat.number}>Seat {seat.number} · {seat.berth}</span>)}</div>}
    {promoted && ticket.status === 'CONFIRMED' && <div className="promotion"><Check size={16} /> Your waitlisted booking was promoted to confirmed.</div>}
    {ticket.replaces && <p className="coach-note">Replacement for {ticket.replaces} · fare difference {money.format(ticket.fare_difference)}</p>}
    <div className="ticket-actions">
      {ticket.status === 'HELD' && <><span className="time-left"><Clock3 size={16} /> {countdown(ticket.expires, now)} remaining</span>
        <button className="primary" disabled={ticket.expires <= now} onClick={() => action('pay', ticket)}>Review simulated payment</button></>}
      {ticket.status === 'CONFIRMED' && <button className="secondary" onClick={() => action('rebook', ticket)}>Find replacement</button>}
      {['HELD', 'CONFIRMED', 'WAITLISTED'].includes(ticket.status) && <button className="plain danger" onClick={() => action('cancel', ticket)}>Cancel</button>}
    </div>
  </article>
}

function TicketsPage({ tickets, now, action, navigate }) {
  return <main className="wrap subpage">
    <div className="section-label">YOUR JOURNEYS</div><h1>My tickets</h1>
    <p className="subpage-copy">Review holds, track your waitlist, and manage bookings from this browser.</p>
    {tickets.length ? <div className="tickets-grid">{tickets.map(ticket => <TicketCard key={ticket.pnr} ticket={ticket} now={now} action={action} />)}</div>
      : <div className="empty-state"><span className="route-icon"><Ticket size={25} /></span><h2>No tickets yet</h2><p>Search for a train to start a booking.</p><button className="primary" onClick={() => navigate('search')}>Find trains <ArrowRight size={17} /></button></div>}
  </main>
}

function LabPage({ data, busy, run }) {
  return <main className="wrap subpage">
    <div className="section-label">CONCURRENCY BENCHMARK</div><h1>Tatkal Lab</h1>
    <p className="subpage-copy">Compare two routing strategies against 1,000 booking attempts each. Both runs use isolated copies of the same 145-seat inventory.</p>
    <button className="primary" disabled={busy} onClick={run}><FlaskConical size={18} />{busy ? 'Running benchmark…' : 'Run benchmark'}</button>
    {data && <section className="benchmark" aria-live="polite">
      <h2>Benchmark results</h2>
      <div className="benchmark-grid">{data.results.map(row => <article className="ticket-card" key={row.mode}>
        <h3>{row.mode === 'hybrid' ? 'Hybrid routing' : 'Always-model baseline'}</h3>
        <dl>{[
          ['Requests', row.requests], ['p50 / p95 local latency', `${row.p50_ms} / ${row.p95_ms} ms`],
          ['Throughput', `${row.throughput} req/s`], ['Modeled calls', row.model_calls],
          ['Estimated cost per 1,000', `$${row.estimated_cost_per_1000.toFixed(5)}`],
          ['Double-bookings', row.audit.double_bookings],
          ['Waitlist promotions after release', row.promoted],
          ['Invalid assignments / groups', `${row.audit.invalid_assignments} / ${row.audit.invalid_group_sizes}`],
          ['Seats accounted for', `${row.audit.available + row.audit.confirmed + row.audit.held} / ${row.audit.capacity}`],
        ].map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
      </article>)}</div>
      <p className="coach-note">{data.workers} workers. {data.latency_scope} {data.cost_scope}</p>
    </section>}
  </main>
}

const starter = 'Tell me your route, date, and preferred berth. I can compare trains, draft a Tatkal booking plan, or find a ticket.'
const samples = ['Book two lower berths from Vizag to Hyderabad tomorrow; Sleeper or 3AC up to ₹2,500', 'Show my tickets']

function Assistant({ close, messages, pending, send, selectTicket, applySearch, session, now, booked }) {
  const [text, setText] = useState('')
  const [plan, setPlan] = useState(null)
  const [showPlan, setShowPlan] = useState(false)
  const end = useRef(null)
  useEffect(() => {
    if (!showPlan) end.current?.scrollIntoView({ block: 'nearest' })
  }, [messages, pending, showPlan])

  function openPlan(initial) {
    setPlan(previous => initial ? { initial, revision: (previous?.revision ?? 0) + 1 } : previous ?? { revision: 0 })
    setShowPlan(true)
  }
  const submit = (value) => { if (value.trim() && !pending) { send(value.trim()); setText('') } }
  return <aside className={showPlan ? 'chat-panel chat-panel--plan' : 'chat-panel'} aria-label="Booking assistant">
    <div className="chat-head">
      {showPlan ? <button className="icon-button" aria-label="Back to chat" onClick={() => setShowPlan(false)}><ArrowLeft size={21} /></button>
        : <span className="banner-icon"><Sparkles size={21} /></span>}
      <div><h2>{showPlan ? 'Smart Tatkal' : 'Booking assistant'}</h2><p>{showPlan ? 'Review or run your booking plan' : 'Plan a journey or find a ticket'}</p></div>
      <button className="icon-button chat-close" aria-label="Close booking assistant" onClick={close}><X size={21} /></button>
    </div>
    {!showPlan && <>
      <div className="chat-tools">
        <button className="secondary" onClick={() => openPlan()} disabled={!session}><Sparkles size={15} /> Smart Tatkal</button>
      </div>
      <div className="chat-messages" aria-live="polite">
        <p className="bubble">{starter}</p>
        {messages.map((entry, index) => <div className={`message ${entry.role}`} key={index}>
          <p className="bubble">{entry.text}</p>
          {entry.masked && <span className="chat-meta"><ShieldCheck size={14} /> Contact details were masked before planning.</span>}
          {entry.routing === 'gemini' && <span className="chat-meta">Gemini · {entry.model_usage.elapsed_ms} ms
            {entry.model_usage.input_tokens != null && ` · ${entry.model_usage.input_tokens} input tokens`}</span>}
          {entry.plan && <button className="secondary" onClick={() => openPlan(entry.plan)}>Open Tatkal plan <ArrowRight size={15} /></button>}
          {entry.options?.length > 0 && <button className="secondary" onClick={() => applySearch(entry)}>View matching trains <ArrowRight size={15} /></button>}
          {entry.tickets?.map(ticket => <button className="chat-ticket" key={ticket.pnr} onClick={() => selectTicket(entry.action, ticket)}>
            <strong>{ticket.train_name}</strong><span>{ticket.pnr} · {ticketStatus(ticket)}</span></button>)}
        </div>)}
        {pending && <p className="bubble">Checking your request…</p>}
        <div ref={end} />
      </div>
      {messages.length === 0 && <div className="samples">{samples.map(sample => <button key={sample} onClick={() => submit(sample)}>{sample}</button>)}</div>}
      <form className="chat-form" onSubmit={event => { event.preventDefault(); submit(text) }}>
        <textarea autoFocus aria-label="Message the assistant" placeholder="Ask about a route or a ticket…" rows="2" maxLength={800} value={text}
          onChange={event => setText(event.target.value)} onKeyDown={event => {
            if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); submit(text) }
          }} />
        <button className="primary icon-button" aria-label="Send message" disabled={pending || !text.trim()}><Send size={18} /></button>
      </form>
    </>}
    {session && plan && <div className="chat-plan-body" hidden={!showPlan}>
      <SmartPlan key={plan.revision} session={session} initial={plan.initial} now={now}
        request={api} money={money} dateLabel={dateLabel} booked={ticket => {
          booked(ticket)
          setShowPlan(false)
        }} />
    </div>}
  </aside>
}

function Dialog({ modal, close, error, busy, onConfirm }) {
  const ref = useRef(null)
  useEffect(() => { if (modal) ref.current.showModal() }, [modal])
  if (!modal) return null
  const { kind, ticket, selection } = modal
  const waitlist = selection && !selection.coach.bookable
  const title = kind === 'cancel' ? 'Cancel this ticket?' : kind === 'pay' ? 'Simulated payment' : waitlist ? 'Join the waitlist' : 'Review your seats'
  const button = kind === 'cancel' ? 'Cancel ticket' : kind === 'pay' ? 'Simulate successful payment' : waitlist ? 'Join waitlist' : 'Hold seats for 2 minutes'
  return <dialog ref={ref} aria-labelledby="dialog-title" onCancel={event => { event.preventDefault(); if (!busy) close() }}>
    <div className="dialog-head"><span className="route-icon"><Ticket size={22} /></span><button className="icon-button" disabled={busy} aria-label="Close dialog" onClick={close}><X size={22} /></button></div>
    <h2 id="dialog-title">{title}</h2>
    {selection ? <>
      <p><strong>{selection.train.name}</strong> · {selection.coach.name}<br />{dateLabel(selection.query.day)} · {selection.query.passengers} {selection.query.passengers === 1 ? 'passenger' : 'passengers'}</p>
      {waitlist ? <p>If enough seats open up, we’ll automatically confirm this booking at the fare below. This demo uses simulated payment.</p>
        : <><div className="seat-chips">{selection.coach.preview_seats.map(seat => <span key={seat.number}>Seat {seat.number} · {seat.berth}</span>)}</div>
          <p>{selection.coach.preference_met ? 'Availability will be checked again when you hold the seats.' : 'This selection includes alternative berths. Continue to accept this mix.'}</p></>}
      <div className="dialog-total"><span>Total fare</span><strong>{money.format(selection.coach.fare * selection.query.passengers)}</strong></div>
    </> : <>
      <p><strong>{ticket.train_name}</strong> · {ticket.pnr}</p>
      {kind === 'cancel' ? <p>{ticket.status === 'WAITLISTED' ? 'This booking will leave the waitlist.' : 'Any seats on this ticket will be released for the next eligible booking.'}</p>
        : <><p>Payment is simulated. No card or payment details are needed.{ticket.replaces && ' A successful payment will replace your original ticket.'}</p>
          <div className="dialog-total"><span>{ticket.replaces ? 'Fare difference' : 'Total fare'}</span><strong>{money.format(ticket.replaces ? ticket.fare_difference : ticket.fare)}</strong></div></>}
    </>}
    {error && <p className="error" role="alert">{error}</p>}
    <div className="dialog-actions"><button className="secondary" onClick={close} disabled={busy}>Back</button><button className={kind === 'cancel' ? 'primary destructive' : 'primary'} disabled={busy} onClick={onConfirm}>{busy ? 'Working…' : button}</button></div>
  </dialog>
}

function App() {
  const [page, setPage] = useState('search')
  const [session, setSession] = useState(null)
  const [query, setQuery] = useState(initialQuery)
  const [tickets, setTickets] = useState([])
  const [result, setResult] = useState(null)
  const [searchBusy, setSearchBusy] = useState(false)
  const [now, setNow] = useState(Date.now() / 1000)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [modal, setModal] = useState(null)
  const [modalError, setModalError] = useState('')
  const [modalBusy, setModalBusy] = useState(false)
  const [chat, setChat] = useState(false)
  const [chatPending, setChatPending] = useState(false)
  const [messages, setMessages] = useState([])
  const [context, setContext] = useState({})
  const [benchmark, setBenchmark] = useState(null)
  const [labBusy, setLabBusy] = useState(false)
  const resultRef = useRef(null)
  const promoted = useRef(null)
  const lock = useRef(false)
  const searchController = useRef(null)

  function navigate(next) {
    setPage(next)
    setError('')
    window.scrollTo(0, 0)
  }

  async function refreshTickets(signal) {
    const list = await api('/tickets', { signal })
    const updated = new Set(list.filter(t => t.events.some(e => e.type === 'WAITLIST_PROMOTED')).map(t => t.pnr))
    if (promoted.current && [...updated].some(pnr => !promoted.current.has(pnr))) {
      setNotice('A waitlisted ticket was promoted to confirmed.')
    }
    promoted.current = updated
    setTickets(list)
  }

  useEffect(() => {
    const controller = new AbortController()
    api('/session', { signal: controller.signal })
      .then(data => {
        setSession(data)
        setQuery(previous => ({ ...previous, day: data.day }))
        return refreshTickets(controller.signal)
      })
      .catch(err => { if (err.name !== 'AbortError') setError(err.message) })
    return () => controller.abort()
  }, [])

  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now() / 1000), 1000)
    if (!session) return () => clearInterval(timer)
    const poll = setInterval(() => refreshTickets().catch(() => {}), 3000)
    return () => { clearInterval(timer); clearInterval(poll) }
  }, [session])

  const displayedQuery = page === 'search' ? result?.query : null
  useEffect(() => {
    if (!displayedQuery) return
    const controller = new AbortController()
    const timer = setInterval(async () => {
      try {
        const options = await api(searchPath(displayedQuery), { signal: controller.signal })
        setResult(previous => previous?.query === displayedQuery ? { ...previous, options } : previous)
      } catch { /* Keep the last successful inventory snapshot until the next poll. */ }
    }, 7000)
    return () => { clearInterval(timer); controller.abort() }
  }, [displayedQuery])

  useEffect(() => {
    if (!notice) return
    const timer = setTimeout(() => setNotice(''), 6500)
    return () => clearTimeout(timer)
  }, [notice])

  function showResults(options, selection) {
    setResult({ options, query: selection })
    setPage('search')
    requestAnimationFrame(() => resultRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }))
  }

  async function search(selection) {
    if (!session) return
    if (selection.origin === selection.destination) { setError('Choose two different stations.'); return }
    if (!selection.day) { setError('Choose a journey date.'); return }
    searchController.current?.abort()
    const controller = new AbortController()
    searchController.current = controller
    setError('')
    setSearchBusy(true)
    try {
      const options = await api(searchPath(selection), { signal: controller.signal })
      showResults(options, selection)
    } catch (err) {
      if (err.name !== 'AbortError') setError(err.message)
    } finally {
      if (searchController.current === controller) setSearchBusy(false)
    }
  }

  function action(kind, ticket) {
    if (kind === 'rebook') {
      setQuery(previous => ({ ...previous, replaces: ticket.pnr, passengers: ticket.passengers, day: ticket.day >= session.day ? ticket.day : session.day }))
      setResult(null)
      navigate('search')
    } else if (kind === 'tickets') {
      navigate('tickets')
    } else {
      setModalError('')
      setModal({ kind, ticket })
    }
  }

  async function mutate() {
    if (lock.current) return
    lock.current = true
    setModalBusy(true)
    setModalError('')
    let updated
    try {
      if (modal.kind === 'reserve') {
        const { train, coach, query: selected, key } = modal.selection
        const validPreference = coach.code === 'CC'
          ? ['Window', 'Aisle'].includes(selected.preference)
          : ['Lower', 'Middle', 'Upper', 'Side lower'].includes(selected.preference)
        updated = await api('/reservations', { method: 'POST', key, body: {
          train: train.train, coach: coach.code, day: selected.day, passengers: selected.passengers,
          waitlist: !coach.bookable, preference: validPreference ? selected.preference : null,
          replaces: selected.replaces || null, accept_alternatives: !coach.preference_met,
        } })
      } else {
        updated = await api(`/tickets/${modal.ticket.pnr}/${modal.kind === 'pay' ? 'confirm' : 'cancel'}`, { method: 'POST' })
      }
      setTickets(previous => [updated, ...previous.filter(ticket => ticket.pnr !== updated.pnr)])
      setModal(null)
      setResult(null)
      setQuery(previous => ({ ...previous, replaces: undefined }))
      navigate('tickets')
      setNotice(updated.status === 'EXPIRED' ? 'The hold expired before payment could be confirmed.' : `${updated.pnr} · ${ticketStatus(updated)}`)
      refreshTickets().catch(() => {})
    } catch (err) {
      setModalError(err.message)
    } finally {
      setModalBusy(false)
      lock.current = false
    }
  }

  async function send(text) {
    setMessages(previous => [...previous, { role: 'user', text }])
    setChatPending(true)
    try {
      const response = await api('/assistant', { method: 'POST', body: { text, context } })
      setContext(response.context)
      setMessages(previous => [...previous, { ...response, role: 'assistant', text: response.message }])
    } catch (err) {
      setMessages(previous => [...previous, { role: 'assistant', text: err.message }])
    } finally { setChatPending(false) }
  }

  async function runLab() {
    setLabBusy(true)
    setError('')
    try { setBenchmark(await api('/benchmark', { method: 'POST' })) }
    catch (err) { setError(err.message) }
    finally { setLabBusy(false) }
  }

  return <>
    <Header page={page} navigate={navigate} openAssistant={() => setChat(true)}
      ticketCount={tickets.filter(ticket => ['HELD', 'CONFIRMED', 'WAITLISTED'].includes(ticket.status)).length} />
    {page === 'search' && <SearchPage query={query} setQuery={setQuery} session={session} search={search} busy={searchBusy}
      result={result} resultRef={resultRef} openAssistant={() => setChat(true)} cancelReplacement={() => {
        setQuery(previous => ({ ...previous, replaces: undefined }))
        setResult(null)
      }} select={selection => { setModalError(''); setModal({ kind: 'reserve', selection }) }} />}
    {page === 'tickets' && <TicketsPage tickets={tickets} now={now} action={action} navigate={navigate} />}
    {page === 'lab' && <LabPage data={benchmark} busy={labBusy} run={runLab} />}
    <footer className="wrap footer"><Logo /><span>Simulated trains, inventory, and payments</span><a href="/docs" target="_blank" rel="noreferrer">API docs <ArrowUpRight size={14} /></a></footer>
    {chat && <Assistant close={() => setChat(false)} messages={messages} pending={chatPending} send={send}
      session={session} now={now} booked={ticket => {
        setTickets(previous => [ticket, ...previous.filter(existing => existing.pnr !== ticket.pnr)])
        setMessages(previous => [...previous, {
          role: 'assistant', text: `${ticket.train_name} · ${ticketStatus(ticket)} · ${money.format(ticket.fare)} total`,
          action: 'tickets', tickets: [ticket],
        }])
        refreshTickets().catch(() => {})
      }}
      selectTicket={(kind, ticket) => { setChat(false); action(kind, ticket) }}
      applySearch={entry => {
        const { origin, destination, day, passengers, preference } = entry.context
        const selection = { origin, destination, day, passengers: passengers || 1, preference: preference || '' }
        setQuery(selection)
        setChat(false)
        showResults(entry.options, selection)
      }} />}
    <Dialog modal={modal} error={modalError} busy={modalBusy} close={() => setModal(null)} onConfirm={mutate} />
    {error && <div role="alert" className="toast error-toast"><span>{error}</span><button className="icon-button" aria-label="Dismiss error" onClick={() => setError('')}><X size={17} /></button></div>}
    {notice && <div role="status" className="toast"><Check size={18} /><span>{notice}</span><button className="icon-button" aria-label="Dismiss notification" onClick={() => setNotice('')}><X size={17} /></button></div>}
  </>
}

createRoot(document.getElementById('root')).render(<App />)
