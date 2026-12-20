import TopBar from '../components/layout/TopBar';
import RolesManagement from '../components/roles/RolesManagement';

export default function RolesPage() {
  return (
    <>
      <TopBar title="Roles Management" />
      <div className="flex-1 overflow-y-auto p-4 md:p-6">
        <RolesManagement />
      </div>
    </>
  );
}
