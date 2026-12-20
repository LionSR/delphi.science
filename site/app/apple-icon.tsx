import { ImageResponse } from 'next/og';
import { OG_COLORS, OgTempleIcon } from '#lib/og.tsx';

export const size = { width: 180, height: 180 };
export const contentType = 'image/png';

export default function AppleIcon() {
	return new ImageResponse(
		(
			<div
				style={{
					width: '100%',
					height: '100%',
					display: 'flex',
					alignItems: 'center',
					justifyContent: 'center',
					background: OG_COLORS.bg,
				}}
			>
				<OgTempleIcon size={132} detailed />
			</div>
		),
		{ ...size },
	);
}
