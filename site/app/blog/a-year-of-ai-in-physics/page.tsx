import { PHYSICS } from '#lib/blog.ts';
import { Issue, issueMetadata } from '../issue.tsx';
import { Columns, Found, Papers, Strip } from '../pictures.tsx';

export const metadata = issueMetadata(PHYSICS);

export default function Page() {
	return (
		<Issue
			post={PHYSICS}
			pictures={{
				turn: ['yellow', <Papers groups={[['July', 40, 6], ['August', 85, 23]]} marked="names GPT-5.6" />],
				uses: ['sky', <Columns rows={[['Jan–Mar', 44, [29, 61]], ['Apr–Jun', 37, [27, 47]], ['Jul–Sep', 52, [46, 58]], ['Oct–Dec', 63, [59, 66]]]} />],
				both: ['green', <Strip parts={[['OpenAI only', 30, '#2ecfa0'], ['Both', 42, '#ffc31f'], ['Anthropic only', 17, '#ff6b3d'], ['Others', 11, '#c9c3b2']]} />],
				unknown: ['orange', <Found papers={1288} found={15} />],
			}}
		/>
	);
}
