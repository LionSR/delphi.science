import { MODELS_AND_LABS } from '#lib/blog.ts';
import { Issue, issueMetadata } from '../issue.tsx';
import { Generations, Stops } from '../metro.tsx';
import { Columns } from '../pictures.tsx';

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
							{ name: 'GPT-5', shares: [91, 96, 95, 93, 95, 79, 70, 59, 73, 54, 48, 40, 28, 36, 26, 27, 22, 24, 13, 17], colour: 'BLUE', label: [1.6, 84] },
							{ name: 'GPT-6', shares: [8, 4, 5, 10, 16, 38, 50, 69, 66, 70, 71, 77, 87, 90, 88, 82, 75, 61, 50, 46], colour: 'YELLOW', label: [13, 95] },
							{ name: 'GPT-6.2', shares: [4, 0, 2, 2, 0, 2, 0, 1, 1, 0, 0, 1, 1, 2, 3, 9, 31, 35, 52, 59], colour: 'RED', label: [11.5, 8] },
						]}
					/>,
				],
				older: ['green', <Stops wide={27} groups={[['name GPT-6.2 or 6.3', 332, 'RED'], ['name only GPT-6.1 or older', 234, 'YELLOW']]} />],
				models: ['navy', <Stops wide={10} groups={[['replaced every model', 37, 'RED'], ['kept at least one', 33, 'YELLOW']]} />],
				labs: ['green', <Stops wide={18} groups={[['kept the same labs', 123, 'BLUE'], ['added the other lab', 22, 'YELLOW'], ['dropped one of the two', 18, 'GREY'], ['changed labs', 5, 'RED']]} />],
				google: ['navy', <Columns rows={[['Jul', 7, [5, 10]], ['Aug', 6, [4, 8]], ['Sep', 6, [5, 7]], ['Oct', 4, [3, 5]], ['Nov', 8, [7, 9]], ['Dec', 8, [7, 10]]]} />],
			}}
		/>
	);
}
