// /submit: unified contribution hub — index a paper/library/dataset, attach a verified reproduction or citation, or register an open mission.
import { me } from '#lib/accounts/session.ts';
import { CitationProposalForm } from '#app/citation-proposal-form.tsx';
import { CopyBlock } from '#app/copy-block.tsx';
import { Define } from '#app/define.tsx';
import { PostForm } from '#app/post-form.tsx';
import { CITATION_RELATIONS, REPRODUCTION_OUTCOMES } from '#lib/records/proposals.ts';
import { MAX_PER_DAY } from '#lib/records/submit.ts';
import { pageMetadata } from '#lib/records/seo.ts';

export const dynamic = 'force-dynamic';
export const metadata = pageMetadata({
	title: 'Submit',
	description: 'Submit a paper, repository or dataset, report a reproduction or citation, or start a mission on Delphi.science.',
	path: '/submit',
});

const MISSION_YAML_EXAMPLE = `title: "my-lib: Open benchmark reproduction queue"
kind: reproduction        # reproduction | certification | formalization | benchmark
summary: "Reproduce published numerical figures and flag discrepancies."
queue_url: https://example.org/queue
skill: AGENTS.md
forum_topic: 5            # Delphi forum topic ID for claiming tasks
tasks:
  - id: fig5-check
    title: "Fig. 5 linewidth check"
    paper: arxiv/1707.05902
    kind: compute
    summary: "Compare converged linewidths against published curves."`;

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
				<a href="/submit?tab=mission" aria-current={tab === 'mission' ? 'page' : undefined}>Mission</a>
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
				<section aria-label="Start an open research mission">
					<p className="submit-intro">
						See <Define term="mission">what a mission is</Define> and the <a href="/missions">current missions</a>.
					</p>
					<ol className="steps steps-long">
						<li>
							<h3>Add <code>mission.yaml</code> to your repository</h3>
							<CopyBlock text={MISSION_YAML_EXAMPLE} label="Copy" />
						</li>
						<li>
							<h3>Submit the repository</h3>
							<div className="submit-line">
								<PostForm kind="submission" owner={who?.login ?? ''} back="/submit?tab=mission" label="GitHub repository" button="Submit" placeholder="github.com/owner/repo" />
							</div>
						</li>
						<li>
							<h3>Open a topic for claiming tasks</h3>
							<p>Start it in the <a href="/forum?section=reproduction#start-topic">Reproduction section</a> and put its number in <code>forum_topic</code>.</p>
						</li>
					</ol>
				</section>
			)}
		</article>
	);
}
