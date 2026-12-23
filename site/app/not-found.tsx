// Shown for an address with no page: a missing record, topic or path.
export const metadata = { title: 'Page not found' };

export default function NotFound() {
	return (
		<article>
			<h1>Page not found</h1>
			<p className="lead">It may have moved, or it is not in the index yet.</p>
			<form action="/" className="search-bar">
				<input name="q" placeholder="Search by title, author or ID, such as arxiv/2406.01234" aria-label="Search" />
				<button>Search</button>
			</form>
			<p className="read-links"><a href="/submit">Submit a paper or repository</a><a href="/">Browse all works</a></p>
		</article>
	);
}
