import { Link } from 'react-router';
import { Brand } from '../components/Brand';
import { paths } from '../lib/paths';

export default function NotFoundPage() {
  return (
    <div className="center-screen">
      <div style={{ maxWidth: 400 }}>
        <Brand />
        <h1 style={{ fontSize: 28, lineHeight: '32px', fontWeight: 500, margin: '24px 0 8px' }}>Nothing at this address</h1>
        <p className="secondary" style={{ marginBottom: 20 }}>
          The link may be from an older version of the demo, or the run it points to was deleted with its workspace.
        </p>
        <p className="codes mismatch" style={{ marginBottom: 24 }}>
          <span className="expected">200</span>
          <span className="arrow">→</span>
          <span className="actual">404</span>
        </p>
        <Link to={paths.home()} className="btn btn-primary">
          Go to the start
        </Link>
      </div>
    </div>
  );
}
