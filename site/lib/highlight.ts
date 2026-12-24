// Colouring for the two languages of the site's install snippets: shell commands and JSON. The pieces join back to the input.
export type CodeLang = 'sh' | 'json';
export type Piece = { text: string; kind?: 'command' | 'flag' | 'string' | 'url' | 'key' | 'value' | 'punct' };

const TOKENS: Record<CodeLang, RegExp> = {
	sh: /(?<url>https?:\/\/[^\s'"]+)|(?<string>'[^']*'|"[^"]*")|(?<punct>&&|\|\||[|;])|(?<flag>(?<=\s)--?[A-Za-z][\w-]*)|(?<word>[^\s'"|;&]+)|(?<space>\s+|.)/g,
	json: /(?<key>"(?:[^"\\]|\\.)*"(?=\s*:))|(?<url>"https?:\/\/(?:[^"\\]|\\.)*")|(?<string>"(?:[^"\\]|\\.)*")|(?<value>-?\d+(?:\.\d+)?|true|false|null)|(?<punct>[{}[\]:,])|(?<space>\s+|.)/g,
};

export function highlight(text: string, lang: CodeLang): Piece[] {
	const pieces: Piece[] = [];
	let start = true; // the next word of a shell line names a command
	for (const match of text.matchAll(TOKENS[lang])) {
		const [name, value] = Object.entries(match.groups!).find(([, v]) => v !== undefined)!;
		let kind: Piece['kind'];
		if (name === 'word') kind = start ? 'command' : undefined;
		else if (name !== 'space') kind = name as Piece['kind'];
		if (name === 'punct' || value.includes('\n')) start = true;
		else if (name !== 'space') start = false;
		const last = pieces.at(-1);
		if (last && last.kind === kind) last.text += value;
		else pieces.push(kind ? { text: value, kind } : { text: value });
	}
	return pieces;
}
