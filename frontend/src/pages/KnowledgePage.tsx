import { useWorkspace } from '../state/workspace';
import { KnowledgeView } from '../components/KnowledgeView';
import { PageSkeleton } from '../components/Skeleton';

export default function KnowledgePage() {
  const { project, documents, loading, refresh } = useWorkspace();
  if (!project || loading) return <PageSkeleton />;
  return <KnowledgeView project={project} documents={documents} onDocumentAdded={refresh} />;
}
