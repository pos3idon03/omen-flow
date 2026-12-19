import { Outlet } from 'react-router-dom';
import Sidebar from './Sidebar';
import ToastContainer from '../shared/Toast';
import UnsentStops from '../shared/UnsentStops';

export default function AppLayout() {
  return (
    <div className="flex h-screen overflow-hidden bg-spotify-black">
      <Sidebar />
      <main className="flex-1 flex flex-col overflow-hidden">
        <UnsentStops />
        <Outlet />
      </main>
      <ToastContainer />
    </div>
  );
}
