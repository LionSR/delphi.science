// Where the missions and the reports can be read as data, in the side column of both pages.
import { SideList } from '#app/page-side.tsx';

export const MissionData = () => (
	<SideList title="Data" links={[
		{ href: '/missions.txt', label: 'Plain text', icon: 'paper' },
		{ href: '/api/v1/missions', label: 'JSON', icon: 'code' },
	]} />
);
