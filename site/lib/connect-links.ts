// Public install links carry only the server URL, never credentials.
// https://code.visualstudio.com/api/extension-guides/ai/mcp#create-an-mcp-installation-or-lookup-url
export function vscodeMcpInstall(url: string, insiders = false): string {
	const editor = insiders ? 'vscode-insiders' : 'vscode';
	const configuration = { name: 'delphi', type: 'http', url };
	const uri = `${editor}:mcp/install?${encodeURIComponent(JSON.stringify(configuration))}`;
	return `https://vscode.dev/redirect?url=${encodeURIComponent(uri)}`;
}

// https://cursor.com/changelog/1-0 (the install page accepts a base64-encoded JSON configuration).
export function cursorMcpInstall(url: string): string {
	const config = Buffer.from(JSON.stringify({ url }), 'utf8').toString('base64');
	return `https://cursor.com/install-mcp?${new URLSearchParams({ name: 'delphi', config })}`;
}
