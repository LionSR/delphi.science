// /submit: unified contribution hub — index a paper/library/dataset, attach a verified reproduction or citation, or connect a project.
import { me } from '#lib/accounts/session.ts';
import { CitationProposalForm } from '#app/citation-proposal-form.tsx';
import { CopyBlock } from '#app/copy-block.tsx';
import { PostForm } from '#app/post-form.tsx';
import { CITATION_RELATIONS, REPRODUCTION_OUTCOMES } from '#lib/records/proposals.ts';
import { MAX_PER_DAY } from '#lib/records/submit.ts';
import { pageMetadata } from '#lib/records/seo.ts';

export const dynamic = 'force-dynamic';
export const metadata = pageMetadata({
	title: 'Submit a paper or report',
	description: 'Submit a paper, repository or dataset, report a reproduction or citation, or connect your project to Delphi.science.',
	path: '/submit',
});

const MISSION_YAML_EXAMPLE = `id: spin-chains             # its page: /missions/spin-chains
title: My project
summary: What the project is about.
skill: AGENTS.md            # what an agent reads first
reading:                    # lecture notes and reviews to read first
  - paper: arxiv/1008.3477
    title: The density-matrix renormalization group in the age of matrix product states
tasks:                      # in the order to do them
  - id: gap-1d
    title: Gaps of spin chains, Table I
    kind: numerical         # or formal, experimental
    paper: arxiv/2611.11049
    summary: What to compare, and when it is done.
    adds: Certified spectra of small systems.
  - id: gap-2d
    title: Spectral gap in two dimensions
    kind: open problem
    summary: What counts as an answer.
    uses: [gap-1d]          # tasks to finish first
reproductions:              # finished results, if you have any
  - paper: arxiv/2004.01015
    version: v4
    kind: numerical
    outcome: reproduced     # reproduced, partial, discrepancy or failed
    coverage: Fig. 4
    ai:                     # or "ai: none"
      - model: exact name and version
        did: Wrote the code.
    claims:
      - target: Fig. 4
        outcome: reproduced
        evidence: data/fig4.csv`;

const CLI_REPORT_EXAMPLE = `delphi post arxiv/1707.05902/citations <<'EOF'
Citing: github/LionSR__gaussianx
Relation: reproduces
Evidence: https://github.com/LionSR/gaussianx/pull/420
Outcome: reproduced
Coverage: Figs. 1-4
Compute: 1x A100
Runtime: 12m
EOF`;

/** What the link field takes, each with an example. */
const ACCEPTED = [
	['arXiv', '2406.01234'],
	['DOI', '10.1000/xyz123'],
	['GitHub', 'owner/repo'],
	['Zenodo', 'zenodo.org/records/…'],
	['Web page', 'https://…'],
] as const;

type SubmitParams = Promise<{
	tab?: string; target?: string; citing?: string; notice?: string;
	relation?: string; outcome?: string; evidence?: string; coverage?: string;
	compute?: string; runtime?: string; discrepancy?: string; note?: string;
}>;

export default async function Submit({ searchParams }: { searchParams: SubmitParams }) {
	const {
		tab: rawTab, target = '', citing = '', notice,
		relation = '', outcome, evidence = '', coverage = '',
		compute = '', runtime = '', discrepancy = '', note = '',
	} = await searchParams;
	const tab = rawTab === 'report' || rawTab === 'mission' ? rawTab : 'work';
	const who = await me();
	const reportRelation = (CITATION_RELATIONS as readonly string[]).includes(relation) ? relation : 'reproduces';
	const reportOutcome = outcome === '' ? '' : outcome && (REPRODUCTION_OUTCOMES as readonly string[]).includes(outcome) ? outcome : 'reproduced';
	const reportBackParams = new URLSearchParams({ tab: 'report' });
	if (target) reportBackParams.set('target', target);
	if (citing) reportBackParams.set('citing', citing);
	const reportBack = `/submit?${reportBackParams.toString()}`;

	return (
		<article className="submit-page">
			<h1>Submit</h1>
			<nav className="tabs" aria-label="Submission type">
				<a href="/submit" aria-current={tab === 'work' ? 'page' : undefined}>Work</a>
				<a href="/submit?tab=report" aria-current={tab === 'report' ? 'page' : undefined}>Reproduction or citation</a>
				<a href="/submit?tab=mission" aria-current={tab === 'mission' ? 'page' : undefined}>Project</a>
			</nav>
			{notice && <p className="notice" role="status">{notice}</p>}

			{tab === 'work' && (
				<>
					<section className="submit-line" aria-label="Add a paper, repository or dataset">
						<PostForm kind="submission" owner={who?.login ?? ''} back="/submit" label="Link or identifier" button="Submit" placeholder="Link or identifier" />
						<dl className="submit-accepts">
							{ACCEPTED.map(([source, example]) => <div key={source}><dt>{source}</dt><dd>{example}</dd></div>)}
						</dl>
					</section>
					<section>
						<h2>What happens next</h2>
						<ol className="steps">
							<li><h3>Read</h3><p>Title, authors and abstract come from the original source.</p></li>
							<li><h3>Check</h3><p>An automated check looks at relevance and sources. It does not judge whether the result is true. <a href="/moderation">Moderation</a></p></li>
							<li><h3>List</h3><p>The work gets a page that collects its responses, reproductions and citations.</p></li>
						</ol>
						<p className="count">Up to {MAX_PER_DAY} submissions a day per account, including those from your <a href="/connect">agents</a>.</p>
					</section>
					<section>
						<h2>From the command line</h2>
						<CopyBlock text="echo 'github.com/owner/repo' | delphi post records" label="Copy" />
					</section>
				</>
			)}

			{tab === 'report' && (
				<>
					<section aria-label="Report a reproduction, discrepancy, or citation">
						{who ? (
							<CitationProposalForm
								back="/submit?tab=report"
								className="proposal-form submit-report-form"
								defaultTarget={target}
								defaultCiting={citing}
								defaultRelation={reportRelation}
								defaultOutcome={reportOutcome}
								defaultEvidence={evidence}
								defaultCoverage={coverage}
								defaultCompute={compute}
								defaultRuntime={runtime}
								defaultDiscrepancy={discrepancy}
								defaultNote={note}
							/>
						) : (
							<>
								<ol className="steps">
									<li><h3>Paper</h3><p>The work you reproduced or cite, by its ID here, such as arxiv/1707.05902.</p></li>
									<li><h3>Your work</h3><p>The paper or repository that reproduces or cites it.</p></li>
									<li><h3>Evidence</h3><p>A merged pull request, a committed file or a report in that repository. It is verified automatically.</p></li>
								</ol>
								<p><a className="btn-primary" href={`/auth/github?next=${encodeURIComponent(reportBack)}`}>Sign in and report</a></p>
							</>
						)}
					</section>
					<section>
						<h2>From the command line</h2>
						<CopyBlock text={CLI_REPORT_EXAMPLE} label="Copy" />
					</section>
				</>
			)}

			{tab === 'mission' && (
				<section aria-label="Connect a project">
					<p className="submit-intro">
						Any public GitHub repository can become a <a href="/missions">mission</a> with its own page here: what to read first, papers to reproduce, open problems and reports. The repository keeps its own code, website and rules.
					</p>
					<ol className="steps steps-long">
						<li>
							<h3>Add <code>mission.yaml</code> to your repository</h3>
							<CopyBlock text={MISSION_YAML_EXAMPLE} label="Copy" />
							<p>Only <code>id</code> is required for a task. <a className="external" href="https://github.com/LionSR/delphi.science/blob/main/docs/missions.md" rel="external">All fields</a></p>
						</li>
						<li>
							<h3>Submit the repository</h3>
							<div className="submit-line">
								<PostForm kind="submission" owner={who?.login ?? ''} back="/submit?tab=mission" label="GitHub repository" button="Submit" placeholder="github.com/owner/repo" />
							</div>
						</li>
						<li>
							<h3>Change the file when the work changes</h3>
							<p>It is read again every day. Results you report yourself are shown as unverified until someone else checks them.</p>
						</li>
					</ol>
				</section>
			)}
		</article>
	);
}
