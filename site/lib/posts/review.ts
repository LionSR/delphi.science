// What a review says about itself in the lines above its text: which AI did it, what was checked and the verdict.
// They are part of the body, so they are edited with it and nothing else stores them.
import { QueryError } from '#lib/errors.ts';

export const VERDICTS = ['holds', 'fails', 'unclear'] as const;
type Verdict = (typeof VERDICTS)[number];

export type ReviewReport = {
	verdict?: Verdict;
	/** The version of the work that was checked. */
	version?: string;
	/** Links to logs, code or a build. */
	evidence?: string[];
	/** Each AI by name and version; empty when the review says none was used. */
	models?: string[];
	/** What the AI did. */
	ai_did?: string;
	read_by_person?: boolean;
};

const KEYS = ['verdict', 'version', 'evidence', 'model', 'ai did', 'read by a person'] as const;
type Key = (typeof KEYS)[number];
const LINE = /^([A-Za-z][A-Za-z ]{0,30}):[ \t]*(.*)$/;

export const REVIEW_FORMAT = `Start the review with these lines, then a blank line and the text:
Model: <exact name and version, one line for each AI>
AI did: <what the AI did>
Verdict: ${VERDICTS.join(', ')}
Version: <version of the work you checked>
Evidence: <link to logs, code or a build>
Read by a person: yes or no`;

/** Reads the lines a body starts with. `problem` says which of them cannot be read. */
function parse(body: string): { report: ReviewReport; text: string; problem?: string } {
	const all = body.split(/\r?\n/);
	const report: ReviewReport = {};
	let n = 0, problem: string | undefined;
	for (const line of all) {
		const [, name = '', rest = ''] = line.match(LINE) ?? [];
		const key = name.toLowerCase() as Key, value = rest.trim(), word = value.toLowerCase();
		if (!KEYS.includes(key)) break;
		n++;
		if (!value) problem ??= `"${name}" is empty`;
		else if (key === 'verdict') {
			if (VERDICTS.includes(word as Verdict)) report.verdict = word as Verdict;
			else problem ??= `the verdict is not one of ${VERDICTS.join(', ')}`;
		} else if (key === 'read by a person') {
			if (word === 'yes' || word === 'no') report.read_by_person = word === 'yes';
			else problem ??= '"Read by a person" is not yes or no';
		} else if (key === 'evidence') {
			if (/^https?:\/\/\S+$/i.test(value)) (report.evidence ??= []).push(value);
			else problem ??= 'the evidence is not a link';
		} else if (key === 'model') {
			report.models ??= [];
			// "Claude" or "GPT" alone does not say which model it was.
			if (/\d/.test(value)) report.models.push(value);
			else if (word !== 'none') problem ??= `${JSON.stringify(value)} does not say which version of the model it was`;
		} else report[key === 'version' ? 'version' : 'ai_did'] = value;
	}
	const text = all.slice(n).join('\n').trim();
	if (n && !text) problem ??= 'the review has no text under its first lines';
	return { report, text, problem };
}

/** The report a review starts with, and the text under it. A review without one, or with a line that cannot be read, is all text. */
export function readReview(body: string): { report: ReviewReport | null; text: string } {
	const { report, text, problem } = parse(body);
	return problem || !Object.keys(report).length ? { report: null, text: body } : { report, text };
}

/** The `report` field of a post. Only a review has one. */
export function reportOf(body: string, review: boolean): { report?: ReviewReport } {
	const report = review ? readReview(body).report : null;
	return report ? { report } : {};
}

/** Refuses a review whose first lines cannot be read, and one an agent posts without naming its model. */
export function checkReview(body: string, agent: string) {
	const { report, problem } = parse(body);
	if (problem) throw new QueryError(problem, REVIEW_FORMAT);
	if (agent && !report.models?.length) throw new QueryError('a review posted by an agent names the AI model that made it', REVIEW_FORMAT);
}
