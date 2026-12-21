// When people responded to a work and what each response does to it: one dot per response, linked to its entry below.
import { claims, Stance } from '#app/stance.tsx';
import { placeOnTimeline } from '#lib/records/timeline.ts';
import { date, STANCES } from '#lib/view.ts';

export type TimelineResponse = { date?: string; stance?: string; title?: string; author?: string; anchor: string };

const COLUMNS = 64;
const DISPUTES = new Set(['refutes', 'questions']);
const tone = (stance?: string) => (!claims(stance) ? undefined : DISPUTES.has(stance) ? 'disputes' : 'supports');

export function RecordTimeline({ responses, published, until }: { responses: TimelineResponse[]; published?: string | null; until: string }) {
	const counts = Object.keys(STANCES).map((s) => [s, responses.filter((r) => r.stance === s).length] as const).filter(([s, n]) => n > 0 && claims(s));
	// Claims sit at the bottom of a stack, on the axis, so they line up and stay visible.
	const { start, placed, rows } = placeOnTimeline([...responses].sort((a, b) => Number(claims(b.stance)) - Number(claims(a.stance))), published, until, COLUMNS);
	return (
		<>
			{counts.length > 0 && <p className="meta stance-counts">{counts.map(([s, n]) => <Stance key={s} stance={s} n={n} />)}</p>}
			{placed.length >= 5 && (
				<div className="timeline">
					<div className="timeline-plot" style={{ height: `${Math.min(rows, 10) * 0.7}rem` }}>
						{placed.map(({ event, column, row }) => (
							<a
								key={event.anchor}
								href={`#${event.anchor}`}
								className={tone(event.stance)}
								style={{ left: `${(100 * (column + 0.5)) / COLUMNS}%`, bottom: `${(100 * row) / Math.max(rows, 1)}%` }}
								title={[date(event.date), claims(event.stance) && event.stance, event.title || event.author].filter(Boolean).join(', ')}
								aria-label={[date(event.date), claims(event.stance) && event.stance, event.title || event.author].filter(Boolean).join(', ')}
							/>
						))}
					</div>
					<p className="timeline-axis"><time dateTime={start}>{date(start)}</time><time dateTime={until}>{date(until)}</time></p>
				</div>
			)}
		</>
	);
}
