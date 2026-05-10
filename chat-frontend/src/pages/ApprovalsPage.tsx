import ApprovalGrid from '../components/approvals/ApprovalGrid';

export default function ApprovalsPage() {
  return (
    <div className="h-full p-6 flex flex-col min-h-0">
      <h1 className="text-xl font-bold text-spotify-white mb-6">Approvals</h1>
      <ApprovalGrid />
    </div>
  );
}
