// Canonical master entry banner, co-existing editions strip, sidebar rows, and talks section for record pages.
import { hostLabel, workRelationLabel, type RecordWork, type WorkMember } from '#lib/records/work-group.ts';
import { date, recordPath, source, tex } from '#lib/view.ts';
import { Icon } from './glyph.tsx';

function memberRole(member: WorkMember): string {
	return workRelationLabel(member.relation, member.source);
}

/** Understated banner shown on secondary/co-existing records pointing to the canonical master entry and siblings. */
export function RecordMasterBanner({ work, currentId }: { work: RecordWork | null; currentId: string }) {
	if (!work || work.is_master) return null;
	const current = work.members.find((m) => m.id === currentId);
	const role = workRelationLabel(current?.relation ?? work.relation, current?.source);
	const siblings = work.members.filter((m) => m.id !== currentId && m.id !== work.id);
	return (
		<aside className="work-master-banner" aria-label="Master entry">
			<p className="work-master-line">
				<span className="pill muted">{role}</span>{' '}
				<span>Part of work — Master entry: </span>
				<a href={recordPath(work.id)}>{tex(work.title)}</a>{' '}
				<code className="work-id-chip">{work.id}</code>
			</p>
			{siblings.length > 0 && (
				<p className="meta work-siblings">
					<span>Also available as</span>
					{siblings.map((m) => (
						<a key={m.id} href={recordPath(m.id)} title={`${memberRole(m)}: ${m.title}`}>
							{memberRole(m)} (<code>{m.id}</code>)
						</a>
					))}
				</p>
			)}
		</aside>
	);
}

/** Compact list of non-talk co-existing postings (arXiv, APP, IACR, Hexagon, Palomar, Zenodo, code) on the master entry. */
export function RecordWorkEditions({
	work,
	currentId,
	repoUrl,
	fromHref,
}: {
	work: RecordWork | null;
	currentId: string;
	repoUrl?: string | null;
	fromHref?: string | null;
}) {
	if (!work || !work.is_master) return null;
	const editions = work.members.filter((m) => m.id !== currentId && m.relation !== 'talk');
	if (!editions.length) return null;
	const skipUrls = new Set([repoUrl, fromHref].filter((u): u is string => Boolean(u)));
	return (
		<section className="work-editions" aria-label="Editions and companions">
			<p className="work-editions-label">Editions &amp; companions</p>
			<ul className="work-editions-list">
				{editions.map((m) => {
					const srcName = source(m.source).name;
					const role = memberRole(m);
					const showExternal = Boolean(m.url && !skipUrls.has(m.url));
					const extLabel = hostLabel(m.url) || srcName;
					return (
						<li key={m.id} className="work-edition-item">
							<span className="pill muted">{srcName}</span>
							<span className="work-edition-role">{role}</span>
							<a className="work-edition-id" href={recordPath(m.id)}><code>{m.id}</code></a>
							{showExternal ? (
								<a className="work-edition-ext external" href={m.url!} rel="external">
									{extLabel}<Icon name="out" />
								</a>
							) : null}
						</li>
					);
				})}
			</ul>
		</section>
	);
}

/** Compact rows inside the record page sidebar `<dl>` linking to the master entry or co-existing IDs and talks. */
export function RecordWorkAside({ work, currentId }: { work: RecordWork | null; currentId: string }) {
	if (!work) return null;
	if (!work.is_master) {
		return (
			<div>
				<dt>Master entry</dt>
				<dd><a href={recordPath(work.id)}>{work.id}</a></dd>
			</div>
		);
	}
	const otherIds = work.members.filter((m) => m.id !== currentId && m.relation !== 'talk');
	const talks = work.members.filter((m) => m.id !== currentId && m.relation === 'talk');
	return (
		<>
			{otherIds.length > 0 && (
				<div>
					<dt>Other IDs</dt>
					<dd className="names">
						{otherIds.map((m) => (
							<a key={m.id} href={recordPath(m.id)} title={`${memberRole(m)}: ${m.title}`}>
								{m.id}
							</a>
						))}
					</dd>
				</div>
			)}
			{talks.length > 0 && (
				<div>
					<dt>Talks</dt>
					<dd className="names">
						{talks.map((m) => (
							<a key={m.id} href={recordPath(m.id)} title={m.title}>
								{tex(m.title)}
							</a>
						))}
					</dd>
				</div>
			)}
		</>
	);
}

/** Dedicated Talks section rendered on a master entry when linked talk records exist. */
export function RecordWorkTalks({ work }: { work: RecordWork | null }) {
	if (!work || !work.is_master) return null;
	const talks = work.members.filter((m) => m.relation === 'talk');
	if (!talks.length) return null;
	return (
		<section id="talks" className="record-section" aria-label="Talks">
			<h2><Icon name="video" />Talks</h2>
			<ul className="works">
				{talks.map((talk) => {
					const host = hostLabel(talk.url);
					return (
						<li key={talk.id} className="work-row">
							<div>
								<a className="work-title" href={recordPath(talk.id)}>{tex(talk.title)}</a>
								<p className="meta">
									<code>{talk.id}</code>
									{talk.url ? (
										<a className="external" href={talk.url} rel="external">
											Watch / slides<Icon name="out" />
										</a>
									) : null}
								</p>
							</div>
							<p className="work-facts">
								{host ? <span>{host}</span> : null}
								{talk.published ? <time dateTime={talk.published}>{date(talk.published)}</time> : null}
							</p>
						</li>
					);
				})}
			</ul>
		</section>
	);
}
