/**
 * Keep the result of `read` in this server process for `seconds`, for every request to use. Requests that come while it
 * is being read wait for the same read. When a new read fails, the last result is used for another `seconds`.
 *
 * This suits a small table that many different pages are computed from: a crawler that opens a thousand filters then
 * costs one query a minute, and not a thousand. The result is shared, so its users must not change it.
 */
export function sharedCopy<T>(read: () => Promise<T>, seconds: number): () => Promise<T> {
	let copy: { value: T; until: number } | undefined;
	let reading: Promise<T> | undefined;
	const refresh = async () => {
		try {
			const value = await read();
			copy = { value, until: Date.now() + seconds * 1000 };
			return value;
		} catch (error) {
			if (!copy) throw error;
			console.error('Using the last copy, because a new one could not be read:', error instanceof Error ? error.message : error);
			copy.until = Date.now() + seconds * 1000;
			return copy.value;
		} finally {
			reading = undefined;
		}
	};
	return async () => (copy && Date.now() < copy.until ? copy.value : (reading ??= refresh()));
}
