import React, { useState } from 'react';
import { Link, useNavigate } from 'react-router';
import { ArrowRight, CodeXml, Loader2, Moon, Play, Sun } from 'lucide-react';
import { Brand } from '../components/Brand';
import { auth } from '../services/api';
import { LIVE_DEMO_URL, REPLAY } from '../services/replay';
import { useSession } from '../state/session';
import { useTheme } from '../lib/theme';
import { useToast } from '../lib/toast';
import { paths } from '../lib/paths';
import './landing.css';

const REPO_URL = 'https://github.com/suyasshx/DevPilot-AI';

type Outcome = 'pass' | 'fail' | 'warn';

/** From a real demo run on POST /orders: 20 tests, 17 passed. These are six of them. */
const ORDERS_PASSED = 17;
const ORDERS_FAILED = 3;
const ORDERS_RUN: { name: string; outcome: Outcome; codes: [number] | [number, number] }[] = [
  { name: "'items[0].quantity' below allowed range (-1) is rejected", outcome: 'fail', codes: [422, 201] },
  { name: 'POST /orders without credentials is rejected with 401', outcome: 'fail', codes: [401, 201] },
  { name: 'Regression: zero quantity is still rejected (BUG-ORD-042)', outcome: 'fail', codes: [422, 201] },
  { name: 'The largest documented values are accepted', outcome: 'pass', codes: [201] },
  { name: "'shipping_address' longer than 500 characters is rejected", outcome: 'pass', codes: [422] },
  { name: "Unlisted value for 'payment_method' is rejected", outcome: 'pass', codes: [422] },
];

/** benchmark/results.json, written by benchmark/run.py. */
const BENCHMARK: { kind: string; found: number; total: number }[] = [
  { kind: 'Accepts invalid input, or refuses valid input', found: 15, total: 15 },
  { kind: 'Server crash', found: 4, total: 4 },
  { kind: 'Missing access control', found: 4, total: 4 },
  { kind: 'Response breaks its schema', found: 7, total: 7 },
  { kind: 'Wrong status code', found: 2, total: 2 },
  { kind: 'Wrong behaviour behind a valid-looking response', found: 3, total: 6 },
];

const ACTION_YAML = `- uses: suyasshx/DevPilot-AI@recovery/devpilot-ai-initial-upload
  with:
    spec: openapi.yaml
    url: http://localhost:8000
    token: \${{ secrets.API_TOKEN }}`;

/** The four bugs planted in the sample API, and what the agent reported for each. */
const CAUGHT: { bug: string; endpoint: string; label: string; outcome: Outcome; codes: React.ReactNode }[] = [
  { bug: 'Negative order quantity accepted', endpoint: 'POST /orders', label: 'Contract violation', outcome: 'fail', codes: <Codes expected={422} actual={201} /> },
  { bug: 'Orders accepted without logging in', endpoint: 'POST /orders', label: 'Contract violation', outcome: 'fail', codes: <Codes expected={401} actual={201} /> },
  { bug: 'Unknown user ID crashes the server', endpoint: 'GET /users/{user_id}', label: 'Execution error', outcome: 'warn', codes: <Codes expected={404} actual={500} /> },
  {
    bug: 'Product price returned as text, not a number',
    endpoint: 'GET /products',
    label: 'Contract violation',
    outcome: 'fail',
    codes: (
      <span className="codes">
        <span className="actual">200</span>
        <span className="note">items[0].price: expected number</span>
      </span>
    ),
  },
];

function Codes({ expected, actual }: { expected: number; actual?: number }) {
  if (actual === undefined || actual === expected)
    return (
      <span className="codes">
        <span className="actual">{expected}</span>
      </span>
    );
  return (
    <span className="codes mismatch">
      <span className="expected">{expected}</span>
      <span className="arrow">→</span>
      <span className="actual">{actual}</span>
    </span>
  );
}

const RunPreview: React.FC = () => (
  <figure className="preview" aria-label="A run of the agent on POST /orders: 17 of 20 tests passed, 3 caught planted bugs">
    <div className="preview-head">
      <span className="method">POST</span>
      <span className="path">/orders</span>
      <span className="preview-pass num">
        <b>{ORDERS_PASSED}</b> of {ORDERS_PASSED + ORDERS_FAILED} passed
      </span>
    </div>
    <div className="cells preview-cells" aria-hidden="true">
      {Array.from({ length: ORDERS_PASSED + ORDERS_FAILED }, (_, i) => (
        <span key={i} className={`cell ${i < ORDERS_PASSED ? 'pass' : 'fail'}`} style={{ animationDelay: `${400 + i * 50}ms` }} />
      ))}
    </div>
    <ol className="preview-rows">
      {ORDERS_RUN.map((t, i) => (
        <li key={i} className={t.outcome} style={{ animationDelay: `${400 + i * 140}ms` }}>
          <span className="preview-name">{t.name}</span>
          <span className={`status ${t.outcome}`}>{t.outcome === 'pass' ? 'Passed' : 'Contract violation'}</span>
          <Codes expected={t.codes[0]} actual={t.codes[1]} />
        </li>
      ))}
    </ol>
    <figcaption>Six tests from a real demo run. Three caught planted bugs: the API accepted what its contract forbids.</figcaption>
  </figure>
);

export default function LandingPage() {
  const { signIn } = useSession();
  const { resolved, toggle } = useTheme();
  const notify = useToast();
  const navigate = useNavigate();
  const [starting, setStarting] = useState(false);

  const openDemo = async () => {
    if (starting) return;
    setStarting(true);
    try {
      signIn(await auth.startDemo());
      navigate(paths.home(), { replace: true });
    } catch (err) {
      notify(err instanceof Error ? err.message : 'The demo could not be started', 'error');
      setStarting(false);
    }
  };

  const demoButton = (extra = '', id?: string) => (
    <button type="button" id={id} className={`btn btn-primary ${extra}`} onClick={openDemo} disabled={starting}>
      {starting ? <Loader2 size={16} strokeWidth={1.5} className="spin" /> : <Play size={16} strokeWidth={1.5} />}
      {starting ? 'Preparing your workspace' : 'Open the demo'}
    </button>
  );

  return (
    <div className="landing">
      <a href="#hero" className="skip-link">
        Skip to content
      </a>
      <header className="landing-nav">
        <Brand />
        <nav aria-label="Page">
          <a href="#caught">What it catches</a>
          <a href="#benchmark">Benchmark</a>
          <a href="#how">How it works</a>
          <a href={REPO_URL}>Source</a>
        </nav>
        <div className="landing-nav-actions">
          <button
            type="button"
            className="btn btn-ghost btn-icon"
            onClick={toggle}
            aria-label={resolved === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}
          >
            {resolved === 'dark' ? <Sun size={16} strokeWidth={1.5} /> : <Moon size={16} strokeWidth={1.5} />}
          </button>
          {!REPLAY && (
            <Link to={paths.signIn()} className="landing-signin">
              Sign in
            </Link>
          )}
          {demoButton('btn-sm landing-nav-cta')}
        </div>
      </header>

      <main>
        <section className="hero" id="hero" tabIndex={-1}>
          <div className="hero-copy">
            <h1>Test your API against its own contract</h1>
            <p>
              DevPilot AI reads your OpenAPI spec, writes a test for every rule in it, runs them against the live API, and shows exactly
              where a response broke the contract.
            </p>
            <div className="hero-actions">
              {demoButton('btn-lg', 'btn-try-demo')}
              {REPLAY && LIVE_DEMO_URL ? (
                <a className="btn btn-secondary btn-lg" href={LIVE_DEMO_URL}>
                  Run it live
                  <ArrowRight size={16} strokeWidth={1.5} />
                </a>
              ) : (
                <a className="btn btn-secondary btn-lg" href={REPO_URL}>
                  <CodeXml size={16} strokeWidth={1.5} />
                  View the source
                </a>
              )}
            </div>
            <p className="hero-note">
              {REPLAY
                ? 'No sign-up. A recorded session of the real agent testing a sample shop API with 4 planted bugs.'
                : 'No sign-up. A private workspace with a sample shop API that has 4 planted bugs.'}
            </p>
          </div>
          <RunPreview />
        </section>

        <section className="landing-section" id="caught" aria-labelledby="caught-title">
          <div className="section-intro">
            <h2 id="caught-title">Every planted bug, caught and explained</h2>
            <p>
              The demo&apos;s shop API ships with four bugs switched on. The agent finds all four and says which promise in the contract each
              one breaks. With the bugs switched off, the same tests pass.
            </p>
          </div>
          <ul className="caught">
            {CAUGHT.map((c) => (
              <li key={c.bug}>
                <span className="caught-bug">{c.bug}</span>
                <span className="mono secondary caught-endpoint">{c.endpoint}</span>
                <span className={`status ${c.outcome}`}>{c.label}</span>
                {c.codes}
              </li>
            ))}
          </ul>
        </section>

        <section className="landing-section" id="benchmark" aria-labelledby="benchmark-title">
          <div className="section-intro">
            <h2 id="benchmark-title">35 of 38 bugs, no false alarms</h2>
            <p>
              Four bugs in a demo prove little, so there is a benchmark: a second API with 38 bugs, switched on one at a time. The three it
              misses return answers that look right, such as a wrong total, and nothing in the contract says otherwise.{' '}
              <a href={`${REPO_URL}/blob/recovery/devpilot-ai-initial-upload/benchmark/RESULTS.md`}>See every bug and the method</a>
            </p>
          </div>
          <ul className="scores">
            {BENCHMARK.map((b) => (
              <li key={b.kind}>
                <span>{b.kind}</span>
                <span className="cells" aria-hidden="true">
                  {Array.from({ length: b.total }, (_, i) => (
                    <span key={i} className={`cell ${i < b.found ? 'pass' : 'missed'}`} />
                  ))}
                </span>
                <span className="num">
                  {b.found} of {b.total}
                </span>
              </li>
            ))}
          </ul>
        </section>

        <section className="landing-section" id="how" aria-labelledby="how-title">
          <div className="section-intro">
            <h2 id="how-title">How it works</h2>
          </div>
          <ol className="steps-row">
            <li>
              <span className="mono muted">01</span>
              <h3>Read the contract</h3>
              <p>Upload an OpenAPI or Swagger file. Every route, parameter, request body and documented response becomes a rule to test.</p>
            </li>
            <li>
              <span className="mono muted">02</span>
              <h3>Ground it in your notes</h3>
              <p>Test rules and past bug reports are indexed. Before writing tests for an endpoint, the agent retrieves the passages that apply.</p>
            </li>
            <li>
              <span className="mono muted">03</span>
              <h3>Run, check, explain</h3>
              <p>Every rule without a test gets one. The tests go to your API, and each failure is labelled: a broken contract, a crash, or a bad test.</p>
            </li>
          </ol>
          <p className="pipeline mono" aria-label="The agent's pipeline">
            contract → retrieval → test writing → contract check → coverage → execution → classification
          </p>
        </section>

        <section className="landing-section" aria-labelledby="ci-title">
          <div className="section-intro">
            <h2 id="ci-title">Or let it guard your pull requests</h2>
            <p>
              The same engine runs as a GitHub Action or a command. The job fails when the API stops matching its contract. This project
              uses it on its own API, and the first run found a real bug.
            </p>
          </div>
          <pre className="code-block landing-code" tabIndex={0} aria-label="GitHub Actions step">
            {ACTION_YAML}
          </pre>
        </section>

        <section className="landing-section landing-cta" aria-labelledby="cta-title">
          <h2 id="cta-title">See it find the bugs</h2>
          <p>The demo takes a few seconds to open and needs no account.</p>
          {demoButton('btn-lg')}
        </section>
      </main>

      <footer className="landing-foot">
        <span>
          Built by <a href="https://github.com/suyasshx">Suyash Dhage</a>
        </span>
        <span>
          <a href={REPO_URL}>Source on GitHub</a> · MIT licence
        </span>
      </footer>
    </div>
  );
}
