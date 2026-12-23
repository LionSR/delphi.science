import { OPEN_MODELS } from '#lib/blog.ts';
import { Issue, issueMetadata } from '../issue.tsx';
import { Columns, Ranking, Strip } from '../pictures.tsx';

export const metadata = issueMetadata(OPEN_MODELS);

export default function Page() {
	return (
		<Issue
			post={OPEN_MODELS}
			pictures={{
				makers: ['peach', <Ranking rows={[['OpenAI', 12134], ['Anthropic', 7951], ['Google', 2880], ['DeepSeek', 137, true], ['Harmonic', 129], ['xAI', 82], ['Moonshot', 75, true], ['Axiom', 62], ['Alibaba', 39, true], ['Zhipu', 30, true], ['Mistral', 14, true], ['Meta', 13, true], ['MiniMax', 9, true]]} />],
				china: ['sky', <Ranking rows={[['DeepSeek', 137, true], ['Moonshot', 75, true], ['Alibaba', 39, true], ['Zhipu', 30, true], ['Mistral', 14, true], ['Meta', 13, true], ['MiniMax', 9, true]]} />],
				alongside: ['green', <Strip parts={[['with a closed model', 74, '#2ecfa0'], ['open only', 26, '#ffc31f']]} />],
				time: ['navy', <Columns rows={[['Jan–Jun', 3.1, [2.1, 4.4]], ['Jul–Sep', 2.1, [1.5, 2.8]], ['Oct–Nov', 2.1, [1.6, 2.7]], ['Dec', 2.5, [1.9, 3.3]]]} />],
				unknown: ['orange', <Strip parts={[['name a company', 86, '#fff6e6'], ['do not', 14, '#ffc31f']]} />],
			}}
		/>
	);
}
