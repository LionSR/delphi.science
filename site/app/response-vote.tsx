// ▲ and ▼ voting on a linked external response (talk, workshop, blog post, paper). Works without JavaScript.
import { voteOnResponse } from './actions.ts';
import type { ResponseVoteTally } from '#lib/records/response-votes.ts';

export function ResponseVote({
	urlKey,
	tally,
	mine,
	back,
}: {
	urlKey: string;
	tally?: ResponseVoteTally;
	mine?: 1 | -1;
	back: string;
}) {
	const up = tally?.up ?? 0;
	const down = tally?.down ?? 0;
	return (
		<form action={voteOnResponse} className="vote response-vote">
			<input type="hidden" name="key" value={urlKey} />
			<input type="hidden" name="back" value={back} />
			<button name="value" value="1" aria-pressed={mine === 1} title="Helpful response" aria-label={`Upvote response (${up})`}>
				▲{up ? ` ${up}` : ''}
			</button>
			<button name="value" value="-1" aria-pressed={mine === -1} title="Unhelpful or off-target response" aria-label={`Downvote response (${down})`}>
				▼{down ? ` ${down}` : ''}
			</button>
		</form>
	);
}
