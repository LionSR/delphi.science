// 3-state AI disclosure coverage bar and legend card for /models.
import { Define } from '#app/define.tsx';
import type { ModelAnalytics } from '#lib/records/ai-models-analytics.ts';
import { n as fmt, percent } from '../activity/format.ts';

export function DisclosureSummary({
	disclosure,
	searchHref,
}: {
	disclosure: ModelAnalytics['disclosure'];
	searchHref: (query: string) => string;
}) {
	if (!(disclosure.checked > 0 && (disclosure.explicitNone > 0 || disclosure.noneFound > 0))) return null;
	const states = [
		{ id: 'declared', label: 'Declares AI use', query: 'is:ai-declared', n: disclosure.declared },
		{ id: 'explicit-none', label: 'States no AI use', query: 'is:no-ai-declared', n: disclosure.explicitNone },
		{ id: 'none-found', label: 'No declaration found', query: 'is:no-ai-disclosure', n: disclosure.noneFound },
	];
	return (
		<section className="disclosure-card" aria-label="AI declaration coverage">
			<div className="disclosure-card-head">
				<span className="ai-ack-kicker">AI declarations <Define term="ai-declaration" /></span>
				<a href={searchHref('is:ai-checked')} className="count">
					{fmt(disclosure.checked)} works checked
				</a>
			</div>
			<div className="disclosure-bar">
				{states
					.filter((state) => state.n > 0)
					.map((state) => (
						<a
							key={state.id}
							tabIndex={-1}
							href={searchHref(state.query)}
							title={state.label + ': ' + fmt(state.n)}
							aria-label={state.label}
							className={'disclosure-seg disclosure-seg-' + state.id}
							style={{ width: (100 * state.n) / disclosure.checked + '%' }}
						/>
					))}
			</div>
			<ul className="disclosure-legend">
				{states.map((state) => (
					<li key={state.id}>
						<a href={searchHref(state.query)}>
							<span className={'trend-swatch disclosure-seg-' + state.id} />
							<span>{state.label}</span>
							<strong>{fmt(state.n)}</strong>
							<span className="n">{percent(state.n / disclosure.checked)}</span>
						</a>
					</li>
				))}
			</ul>
		</section>
	);
}
