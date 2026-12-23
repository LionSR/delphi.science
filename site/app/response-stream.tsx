// Compact uncollapsed response stream rendered inside homepage items for sort=responded and response:* views.
import { Stance } from '#app/stance.tsx';
import {
	responseTypeInfo,
	youtubeMiniThumbnailUrl,
	youtubeStartSeconds,
	youtubeWatchUrl,
	type FeedResponsePreview,
} from '#lib/records/responses.ts';
import { date, excerpt, recordPath, tex } from '#lib/view.ts';

export function ResponseStreamPreview({ recordId, preview }: { recordId: string; preview: FeedResponsePreview }) {
	if (!preview.items.length && !preview.reception) return null;
	const discussedHref = `${recordPath(recordId)}#discussed`;
	const remaining = Math.max(0, preview.total - preview.items.length);

	return (
		<div className="response-stream-box">
			{preview.reception && (
				<p className="stream-reception">
					<strong>Reception:</strong> {tex(preview.reception)}
				</p>
			)}
			<ul className="response-stream">
				{preview.items.map((item) => {
					const typeLabel = responseTypeInfo(item.type)?.label;
					const href = item.record
						? recordPath(item.record)
						: item.youtubeId
							? youtubeWatchUrl(item.youtubeId, youtubeStartSeconds(item.url))
							: item.url;
					const label = item.title || (item.type === 'post' ? `Post by ${item.author || 'X'}` : item.url);
					return (
						<li key={item.url} className="stream-row">
							{item.youtubeId && (
								<a className="stream-thumb" href={discussedHref} aria-label={`Watch talk on Delphi: ${label}`}>
									<img src={youtubeMiniThumbnailUrl(item.youtubeId)} alt="" loading="lazy" decoding="async" />
									<span className="stream-thumb-play" aria-hidden="true">▶</span>
								</a>
							)}
							<div className="stream-body">
								<p className="stream-head">
									{typeLabel ? <span className="pill">{typeLabel}</span> : null}
									<Stance stance={item.stance} />
									{item.author ? <span className="stream-author">{item.author}</span> : null}
									<a className="stream-title" href={href} rel={item.record ? undefined : 'external'}>
										{tex(label)}
									</a>
									{item.site && item.site !== 'YouTube' ? <span className="stream-site">{item.site}</span> : null}
									{item.date ? <time className="stream-date" dateTime={item.date}>{date(item.date)}</time> : null}
								</p>
								{item.text ? <p className="stream-excerpt">{tex(excerpt(item.text))}</p> : null}
							</div>
						</li>
					);
				})}
			</ul>
			{remaining > 0 && (
				<p className="stream-more">
					<a href={discussedHref}>View all {preview.total} responses →</a>
				</p>
			)}
		</div>
	);
}
