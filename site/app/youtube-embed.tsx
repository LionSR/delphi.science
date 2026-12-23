'use client';
// Click-to-play native YouTube embed using privacy-enhanced youtube-nocookie.com.
// Shows the native YouTube poster thumbnail until clicked so pages with many talks stay fast.
import { useState } from 'react';
import { formatDuration, youtubeEmbedUrl, youtubeThumbnailUrl } from '#lib/records/responses.ts';

export function YouTubeEmbed({ videoId, title, start, duration }: { videoId: string; title: string; start?: number; duration?: number }) {
	const [playing, setPlaying] = useState(false);
	const durLabel = formatDuration(duration);

	if (playing) {
		return (
			<div className="youtube-frame">
				<iframe
					src={youtubeEmbedUrl(videoId, start)}
					title={title}
					allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share"
					referrerPolicy="strict-origin-when-cross-origin"
					allowFullScreen
				/>
			</div>
		);
	}

	return (
		<div className="youtube-frame">
			<button
				type="button"
				className="youtube-poster"
				onClick={() => setPlaying(true)}
				aria-label={`Play video: ${title}`}
			>
				<img src={youtubeThumbnailUrl(videoId)} alt="" loading="lazy" decoding="async" />
				<span className="youtube-play" aria-hidden="true">
					<svg viewBox="0 0 68 48" width="56" height="40">
						<path
							className="youtube-play-bg"
							d="M66.52 7.74c-.78-2.93-2.49-5.41-5.42-6.19C55.79.13 34 0 34 0S12.21.13 6.9 1.55c-2.93.78-4.63 3.26-5.42 6.19C.06 13.05 0 24 0 24s.06 10.95 1.48 16.26c.78 2.93 2.49 5.41 5.42 6.19C12.21 47.87 34 48 34 48s21.79-.13 27.1-1.55c2.93-.78 4.64-3.26 5.42-6.19C67.94 34.95 68 24 68 24s-.06-10.95-1.48-16.26z"
						/>
						<path d="M45 24 27 14v20" fill="#fff" />
					</svg>
				</span>
				{durLabel && <span className="youtube-duration">{durLabel}</span>}
			</button>
		</div>
	);
}
