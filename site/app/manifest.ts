import type { MetadataRoute } from 'next';
import { DESCRIPTION } from '#lib/agent-discovery.ts';
import { NAME } from '#lib/view.ts';

export default function manifest(): MetadataRoute.Manifest {
	return {
		name: `${NAME} — AI and human–AI paper discovery`,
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
