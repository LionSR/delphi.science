// What happened to a work after publication: responses, papers and code on one time axis, each dot linked to its entry below.
import { Icon } from '#app/glyph.tsx';
import { claims } from '#app/stance.tsx';
import { monthLabel } from '#app/activity/months.ts';
import { monthTicks, placeOnTimeline, timelineStart } from '#lib/records/timeline.ts';
import { date } from '#lib/view.ts';

export type TimelineEvent = { date?: string | null; stance?: string; title?: string; who?: string; anchor: string };

const COLUMNS = 60;
const TALLEST = 8; // dots in a stack before the lane packs them closer
const DISPUTES = new Set(['refutes', 'questions']);
const tone = (stance?: string) => (!claims(stance) ? undefined : DISPUTES.has(stance) ? 'disputes' : stance === 'priority' ? 'priority' : 'supports');

export function RecordTimeline({ responses, papers, code, published, until, note }: {
	responses: TimelineEvent[];
	papers: TimelineEvent[];
	code: TimelineEvent[];
	published?: string | null;
	until: string;
	/** Said below the axis when the lanes leave something out. */
	note?: string;
}) {
	const start = timelineStart(published, responses, until, [...papers, ...code]);
	if (!start) return null;
	// Claims sit at the bottom of a stack, on the line, so they align and stay visible.
	const ordered = [...responses].sort((a, b) => Number(claims(b.stance)) - Number(claims(a.stance)));
	const lanes = ([['Responses', 'response', '#discussed', ordered], ['Papers', 'paper', '#citations', papers], ['Code', 'code', '#citations', code]] as const)
		.map(([label, icon, href, events]) => ({ label, icon, href, ...placeOnTimeline([...events], start, until, COLUMNS) }))
		.filter((l) => l.placed.length > 0);
	if (lanes.reduce((n, l) => n + l.placed.length, 0) < 5) return null;
	// The one event to name on the chart itself: the first dispute, or else the first technical claim.
	const claimed = lanes.find((l) => l.label === 'Responses')?.placed.filter((p) => p.event.who && claims(p.event.stance)) ?? [];
	const byDate = claimed.sort((a, b) => String(a.event.date).localeCompare(String(b.event.date)));
	const named = byDate.find((p) => tone(p.event.stance) === 'disputes') ?? byDate[0];
	const long = until.slice(0, 4) !== start.slice(0, 4);
	return (
		<section className="timeline" aria-label="Since publication">
			{lanes.map(({ label, icon, href, placed, rows }) => (
				<div className="timeline-lane" key={label}>
					<a href={href}><Icon name={icon} />{label} <span>{placed.length}</span></a>
					<div className="timeline-plot" style={{ height: `${Math.min(rows, TALLEST) * 0.7}rem` }}>
						{named && label === 'Responses' && (
							<span
								className={`timeline-note ${tone(named.event.stance)}`}
								style={named.column < COLUMNS / 2 ? { left: `${(100 * (named.column + 0.5)) / COLUMNS}%` } : { right: `${100 - (100 * (named.column + 0.5)) / COLUMNS}%` }}
								data-end={named.column < COLUMNS / 2 ? undefined : true}
								aria-hidden="true"
							>
								{named.event.who}: {named.event.stance}
							</span>
						)}
						{placed.map(({ event, column, row }) => {
							const text = [date(event.date), claims(event.stance) && event.stance, event.title || event.who].filter(Boolean).join(', ');
							return (
								<a
									key={event.anchor}
									href={`#${event.anchor}`}
									className={tone(event.stance)}
									style={{ left: `${(100 * (column + 0.5)) / COLUMNS}%`, bottom: `${(100 * row) / rows}%` }}
									title={text}
									aria-label={text}
								/>
							);
						})}
					</div>
				</div>
			))}
			<p className="timeline-axis">
				<time dateTime={start}>{date(start)}</time>
				{monthTicks(start, until).map(({ month, share }) => <time key={month} dateTime={month} className="tick" data-early={share < 0.36 || undefined} data-late={share > 0.64 || undefined} style={{ left: `${100 * share}%` }}>{monthLabel(month, long)}</time>)}
				<time dateTime={until}>{date(until)}</time>
			</p>
			{note && <p className="count">{note}</p>}
		</section>
	);
}
