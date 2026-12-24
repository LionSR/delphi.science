import { MODELS_AND_LABS } from '#lib/blog.ts';
import { Issue, issueMetadata } from '../issue.tsx';
import { Generations, Routes, Stops, Words } from '../metro.tsx';

export const metadata = issueMetadata(MODELS_AND_LABS);

export default function Page() {
	return (
		<Issue
			post={MODELS_AND_LABS}
			pictures={{
				waves: [
					'navy',
					<Generations
						weeks={20}
						months={[['Aug', 0], ['Sep', 4], ['Oct', 8.5], ['Nov', 13], ['Dec', 17]]}
						lines={[
							{ name: 'GPT-5', shares: [91, 96, 95, 93, 95, 78, 70, 59, 73, 54, 48, 40, 28, 35, 28, 26, 24, 24, 15, 16], colour: 'BLUE', label: [1.6, 84] },
							{ name: 'GPT-6', shares: [8, 4, 5, 10, 16, 38, 50, 69, 65, 69, 70, 77, 87, 90, 86, 82, 73, 61, 51, 46], colour: 'YELLOW', label: [13, 95] },
							{ name: 'GPT-6.2', shares: [4, 0, 2, 2, 0, 2, 0, 1, 1, 0, 0, 1, 1, 2, 2, 9, 30, 35, 50, 58], colour: 'RED', label: [11.5, 8] },
						]}
					/>,
				],
				labs: ['green', <Stops wide={19} groups={[['kept the same labs', 133, 'BLUE'], ['added the other lab', 26, 'YELLOW'], ['dropped one of the two', 19, 'GREY'], ['changed labs', 4, 'RED']]} />],
				routes: [
					'navy',
					<Routes
						people={[
							['Strominger', [['Feb', 'O'], ['Jun', 'O'], ['Aug', 'O'], ['Aug', 'O'], ['Sep', 'O'], ['Nov', 'O']]],
							['Yau', [['Sep', 'OA'], ['Oct', 'O'], ['Dec', 'O'], ['Dec', 'O'], ['Dec', 'O']]],
							['Vafa', [['Sep', 'OA'], ['Oct', 'A'], ['Oct', 'OA'], ['Nov', 'O'], ['Dec', 'OA']]],
							['Cirac', [['Jul', 'OA'], ['Sep', 'OA'], ['Nov', 'O'], ['Nov', 'O'], ['Dec', 'A']]],
							['Sen', [['May', 'O'], ['Oct', 'OAG'], ['Oct', 'OAG'], ['Nov', 'A'], ['Dec', 'A']]],
						]}
					/>,
				],
				change: [
					'green',
					<Words
						papers={[
							{ head: '28 May', labs: 'O', lines: ['“We acknowledge ChatGPT for', 'providing useful information.”'] },
							{ head: 'October, two papers', labs: 'OAG', lines: ['“ChatGPT, Claude and an internal', 'model at Google DeepMind”'] },
							{ head: '25 November', labs: 'A', lines: ['“assistance from AI tool Claude”'] },
							{ head: '21 December', labs: 'A', lines: ['“assistance from AI tool Claude”'] },
						]}
					/>,
				],
				alone: [
					'navy',
					<Words
						papers={[
							{ head: 'Edward Witten, Claude Opus 5.5', labs: 'A', lines: ['“Assistance on many details”'] },
							{ head: 'Jared Duker Lichtman, GPT-6 Astra', labs: 'O', lines: ['“writing up the article, checking”'] },
							{ head: 'Patrick Hayden, Gemini 4 Argon', labs: 'G', lines: ['“most of the detailed mathematical', 'reasoning and proof construction”'] },
							{ head: 'Matthew Schwartz, Claude Fable 5.1', labs: 'A', lines: ['Calculations “largely performed by AI”'] },
						]}
					/>,
				],
			}}
		/>
	);
}
