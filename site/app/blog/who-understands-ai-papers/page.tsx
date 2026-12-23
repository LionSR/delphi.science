import { UNDERSTOOD } from '#lib/blog.ts';
import { Issue, issueMetadata } from '../issue.tsx';
import { Columns, Found, Strip, Understood } from '../pictures.tsx';

export const metadata = issueMetadata(UNDERSTOOD);

export default function Page() {
	return (
		<Issue
			post={UNDERSTOOD}
			pictures={{
				written: ['peach', <Understood groups={[['AI alone', 5029, [7, 46, 47]], ['People and AI', 2191, [39, 59, 2]], ['People', 246, [94, 5, 1]]]} />],
				people: ['navy', <Strip parts={[['never', 76, '#2ecfa0'], ['sometimes', 7, '#ffc31f'], ['always', 17, '#ff6b3d']]} />],
				growing: ['sky', <Columns rows={[['October', 19], ['November', 28], ['December', 34]]} />],
				checks: ['orange', <Found papers={2401} found={573} wide={55} />],
			}}
		/>
	);
}
