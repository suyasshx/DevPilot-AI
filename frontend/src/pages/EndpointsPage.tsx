import { useNavigate } from 'react-router';
import { useWorkspace } from '../state/workspace';
import { SpecsView } from '../components/SpecsView';
import { PageSkeleton } from '../components/Skeleton';
import { paths } from '../lib/paths';

export default function EndpointsPage() {
  const { project, specs, endpoints, loading, refresh } = useWorkspace();
  const navigate = useNavigate();
  if (!project || loading) return <PageSkeleton />;
  return (
    <SpecsView
      project={project}
      specs={specs}
      endpoints={endpoints}
      onSpecUploaded={refresh}
      onTestAll={() => navigate(paths.runWholeApi(project.slug))}
      onSelectEndpointForTest={(ep) => navigate(paths.runAgent(project.slug, ep.id))}
    />
  );
}
