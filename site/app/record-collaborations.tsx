import { modelInfo } from '#lib/records/ai-models-catalog.ts';
import type { AiCollaboration } from '#lib/records/collaborations.ts';
import { date } from '#lib/view.ts';
import { ProviderLogo } from './provider-logos.tsx';

const LEVEL_LABELS = {
	exact_model: 'Exact model disclosed',
	model_family: 'Model family disclosed',
	tool_only: 'Tool family only',
} as const;

const KIND_LABELS = {
	pr_body: 'Pull request disclosure',
	branch: 'Branch name',
	commit_trailer: 'Commit trailer',
	history: 'Repository history',
} as const;

function sourceLabel(event: AiCollaboration): string {
	const ref = event.evidenceUrl.match(/\/pull\/(\d+)(?:$|[?#])/);
	if (ref) return `PR #${ref[1]}`;
	const commit = event.evidenceUrl.match(/\/commit\/([0-9a-f]+)/i);
	if (commit) return `commit ${commit[1].slice(0, 7)}`;
	return event.evidenceKind === 'history' ? 'History' : 'Evidence';
}

function CollaborationItem({ event }: { event: AiCollaboration }) {
	const primary = modelInfo(event.modelId) || modelInfo(event.toolIds[0] ?? '');
	const tools = event.toolIds
		.map((id) => modelInfo(id))
		.filter((tool) => tool && tool.id !== event.modelId && tool.label !== event.agentLabel);
	return (
		<li className="collaboration-item">
			<div className="collaboration-head">
				<span className="collaboration-agent">
					<ProviderLogo provider={primary?.provider ?? 'other'} size={14} />
					<strong>{event.agentLabel}</strong>
				</span>
				<span className="pill muted">{event.role}</span>
			</div>
			<p className="meta collaboration-meta">
				{tools.length > 0 && <span>via {tools.map((tool) => tool!.label).join(', ')}</span>}
				{event.contributor && <span>by {event.contributor}</span>}
				{event.disclosedAt && <time dateTime={event.disclosedAt}>{date(event.disclosedAt)}</time>}
				<a className="external" href={event.evidenceUrl} rel="external">{sourceLabel(event)}</a>
			</p>
			<details className="collaboration-evidence">
				<summary>{LEVEL_LABELS[event.evidenceLevel]}<span> · {KIND_LABELS[event.evidenceKind]}</span></summary>
				<blockquote>{event.rawEvidence}</blockquote>
			</details>
		</li>
	);
}

export function RecordAiCollaborations({ events, preview = 8 }: { events: AiCollaboration[]; preview?: number }) {
	if (!events.length) return null;
	const repositories = [...new Set(events.map((event) => event.repository))];
	const shown = events.slice(0, preview);
	const remaining = events.slice(preview);
	return (
		<section id="ai-collaboration" className="record-section collaboration-section" aria-labelledby="ai-collaboration-title">
			<div className="author-section-heading">
				<h2 id="ai-collaboration-title">AI collaboration history</h2>
				<p className="count">{events.length} {events.length === 1 ? 'evidence entry' : 'evidence entries'} · {repositories.join(', ')}</p>
			</div>
			<p className="count">Reported in linked repository activity. Model versions appear only when explicitly named.</p>
			<ol className="collaboration-list">
				{shown.map((event) => <CollaborationItem key={event.evidenceKey} event={event} />)}
			</ol>
			{remaining.length > 0 && (
				<details className="collaboration-more">
					<summary>Show {remaining.length} more {remaining.length === 1 ? 'event' : 'events'}</summary>
					<ol className="collaboration-list" start={preview + 1}>
						{remaining.map((event) => <CollaborationItem key={event.evidenceKey} event={event} />)}
					</ol>
				</details>
			)}
		</section>
	);
}
