// Shared verbatim AI acknowledgement / "no AI" declaration feed rendered on /models.
import { ModelLogoBadges } from '#app/ai-model-logos.tsx';
import type { AiAcknowledgement } from '#lib/records/ai-models-catalog.ts';
import { aiUseInfo } from '#lib/records/ai-uses.ts';
import { date, recordPath, source, tex } from '#lib/view.ts';

export type AckFeedItem = {
	id: string;
	title: string;
	source: string;
	published: string;
	subject: string;
	authors: string[];
	ack: AiAcknowledgement;
	badgeRecord: Record<string, unknown>;
	showNames?: boolean;
};

export function AcknowledgementFeed({
	headingId,
	title,
	subtitle,
	moreHref,
	moreLabel,
	items,
}: {
	headingId: string;
	title: string;
	subtitle?: string;
	moreHref?: string;
	moreLabel?: string;
	items: AckFeedItem[];
}) {
	if (!items.length) return null;
	return (
		<section className="record-section" aria-labelledby={headingId}>
			<div className="author-section-heading">
				<div>
					<h2 id={headingId}>{title}</h2>
					{subtitle && <p className="count">{subtitle}</p>}
				</div>
				{moreHref && moreLabel && (
					<p className="count">
						<a href={moreHref}>{moreLabel}</a>
					</p>
				)}
			</div>
			<ol className="ack-feed">
				{items.map((item) => {
					const tag = source(item.source);
					return (
						<li key={item.id} className="ack-feed-item">
							<a className="title" href={recordPath(item.id)}>
								{tex(item.title)}
							</a>
							<p className="authors">
								{item.authors.length > 0 && <span className="authors-names">{item.authors.join(', ')}</span>}
								<ModelLogoBadges sharedLogos record={item.badgeRecord} showNames={item.showNames} />
							</p>
							<p className="meta">
								<a className="tag" href={tag.href}>
									{tag.name}
								</a>
								{item.published ? <time dateTime={item.published}>{date(item.published)}</time> : null}
								{item.subject ? <code>{item.subject}</code> : null}
								{(item.ack.uses ?? []).map((u) => {
									const info = aiUseInfo(u);
									return (
										<a key={u} className="tag" href={`/?q=${encodeURIComponent(`use:${u}`)}&sort=newest`} title={info?.description}>
											{info?.shortLabel ?? u}
										</a>
									);
								})}
							</p>
							{item.ack.quote && (
								<blockquote className="ai-ack-quote">
									<p>“{tex(item.ack.quote)}”</p>
								</blockquote>
							)}
						</li>
					);
				})}
			</ol>
		</section>
	);
}
