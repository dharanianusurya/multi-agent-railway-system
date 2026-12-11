# Berthwise

Berthwise is a simulated Indian railway booking app with form-based search, a LangGraph assistant, and a transactional Tatkal booking engine. The inventory includes 145 seats across six trains and five corridors on each searchable date. All fares, schedules, and payments are simulation data.

## Run locally

Requirements are Python 3.11+ and Node.js 20.19+ or 22.12+.

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
npm --prefix web ci
npm --prefix web run build
python -m uvicorn backend.main:app --port 3000
```

On Windows PowerShell, activate the virtual environment with `.\.venv\Scripts\Activate.ps1` before installing Python dependencies. Open <http://127.0.0.1:3000> for the app or <http://127.0.0.1:3000/docs> for the API. SQLite stores data in `data/berthwise.db` by default. Set `BERTHWISE_DB` to change the location.

For frontend development, run Uvicorn on local port 8000, then run `npm --prefix web run dev` in another terminal and use Vite's printed URL.

## Try the app

1. Search from Visakhapatnam to Hyderabad, or ask the assistant for three lower berths on that route tomorrow.
2. Review a class, open its seat map, and hold a selection. Open My tickets and confirm the reservation using simulated payment before the 120-second hold expires.
3. Use a second browser profile to try the waitlist. Fill the 15 seats on Garib Rath in the first profile, join the waitlist in the second profile, then cancel a confirmed ticket in the first. The second profile will display a confirmed ticket with its original PNR when enough seats open for its place in the queue.
4. Open Tatkal Lab and run the benchmark. It submits 1,000 requests per mode against isolated databases and exercises cancellation, expiry, and waitlist recovery. Local latency includes time waiting for a worker. The comparison estimates model-call cost using a configurable per-call assumption in `run_benchmark`. It makes zero model calls and excludes model network latency.

### Smart Tatkal and saved plans

- Open **Ask assistant → Smart Tatkal**, or ask “Book two lower berths from Vizag to Hyderabad tomorrow; Sleeper or 3AC up to ₹2,500.” The assistant drafts a plan to review in the same panel.
- Set the total budget for the whole group, allowed classes, berth flexibility, and the booking action. **Hold for 2 minutes** leaves checkout to you. **Confirm with simulated payment** creates a confirmed ticket immediately when seats fit.
- The engine ranks in-budget options with matching berths first, then by your class priority and fare. It checks live inventory again when you run the plan. Waitlist fallback requires explicit consent and can assign an alternate berth on promotion.
- **Save plan** keeps the plan in this browser. Use **Run saved plan** when ready. Repeating the same saved run retrieves its existing ticket. Simulated windows open one day before travel at 10:00 IST for AC and 11:00 IST for Sleeper. Smart Tatkal uses these times and runs on click.

### Optional Gemini setup

The LangGraph workflow runs with its built-in rules and read-only tools by default. To enable Gemini for requests with missing trip details, set `GEMINI_API_KEY` in the server environment before starting Uvicorn. Set `GEMINI_MODEL` to choose a model. The default is `gemini-2.5-flash-lite`. Prompts are screened for common contact and numeric ID formats. Structured trip details go through server validation. Provider errors fall back to the rules workflow.

## Booking rules

- A reservation uses an idempotency key. Group holds allocate all requested seats in a single SQLite write transaction.
- The waitlist follows first-in, first-out order for each train, date, and class. A smaller party waits behind an earlier group until the group can be seated together. Joining the queue accepts automatic confirmation at the quoted simulated fare.
- Rebooking holds the replacement separately. Confirmation atomically switches the booking to the replacement and releases the original seats. An expired replacement leaves the original ticket confirmed.
- A browser-session cookie grants access to tickets in that session. Open a separate browser profile to simulate a different passenger.
- LangGraph proposes searches and reads ticket state. Booking mutations go through explicit review actions and the transaction engine.

## Tests

```sh
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

The tests cover concurrent claims on the final seat, idempotency, FIFO group promotion after cancellation, expiry and recovery across restarts, atomic rebooking, departure-date isolation, malformed prompts, negation, redaction, and ticket ownership.

Smart Tatkal tests cover opening windows, budget limits, berth and waitlist consent, rechecking changed inventory, and concurrent reruns.
