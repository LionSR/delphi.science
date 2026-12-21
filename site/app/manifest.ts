import type { MetadataRoute } from 'next';
import { DESCRIPTION, SITE_TITLE } from '#lib/agent-discovery.ts';

export default function manifest(): MetadataRoute.Manifest {
	return {
		name: SITE_TITLE,
		short_name: 'Delphi',
		description: DESCRIPTION,
		start_url: '/',
		display: 'standalone',
		background_color: '#fbfbfd',
		theme_color: '#1d54a6',
		icons: [
			{ src: '/icon.svg', sizes: 'any', type: 'image/svg+xml' },
			{ src: '/apple-icon', sizes: '180x180', type: 'image/png' },
		],
	};
}
