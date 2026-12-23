import { THANKS } from '#lib/blog.ts';
import { DaysAndMinutes, Forty, Lesson, NewTitle, PepTalk, Reader, Report, Rewrite } from '../comic.tsx';
import { Issue, issueMetadata } from '../issue.tsx';

export const metadata = issueMetadata(THANKS);

export default function Page() {
	return (
		<Issue
			post={THANKS}
			pictures={{
				lesson: ['peach', <Lesson />],
				stopped: ['sky', <PepTalk />],
				minutes: ['yellow', <DaysAndMinutes />],
				forty: ['peach', <Forty />],
				title: ['sky', <NewTitle />],
				report: ['yellow', <Report />],
				rewrite: ['peach', <Rewrite />],
				people: ['sky', <Reader />],
			}}
		/>
	);
}
