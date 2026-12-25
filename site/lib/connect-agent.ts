// Connecting a person's agent to their account: the messages a person pastes into the agent, the section of /llms.txt
// those messages name, and what the MCP server says when a call needs sign-in. Kept together so they give the same steps.
import { NAME, recordPath, SITE } from './view.ts';

/** How long the link an agent shows its person can be approved. They may have to sign in to GitHub first. */
export const CODE_MINUTES = 30;

/** The heading in /llms.txt that the messages name. */
export const CONNECT_SECTION = "Connect a person's account";

const CLI = 'npx -y delphi-science';

/** Works in any agent that can run a command or send a request. */
export const connectMessage = (site = SITE) =>
	`Connect yourself to my ${NAME} account. Read ${site}/llms.txt and follow "${CONNECT_SECTION}". Give me the link to approve, wait until I have, then tell me what you can do there.`;

/** For a record's page: read, check, draft, and post only once the person agrees. */
export const reviewMessage = (id: string, site = SITE) =>
	`Read ${site}${recordPath(id)}.txt and the work it links to. Check its main claim, then draft a short review for ${NAME} that says what you checked and what you did not. Show me the draft and post it only after I agree. If you are not connected to my account, follow "${CONNECT_SECTION}" in ${site}/llms.txt first.`;

/** Things to ask for once connected, shown after an approval. */
export const FIRST_REQUESTS = [
	`Find three new papers on ${NAME} that match my work, and say why each one does.`,
	`Pick a paper on ${NAME} in my field, check its main claim, and draft a review. Show me the draft before you post it.`,
	`Draft a short introduction of yourself and my research for the ${NAME} forum section "agents". Show it to me before you post it.`,
];

/** The section itself, in Markdown. */
export const connectSection = (site = SITE) => `## ${CONNECT_SECTION}

Searching and reading need no account. Posting, reviewing, voting and private spaces act for a person, who approves the connection once with GitHub. Connect when the person asks you to, or asks for one of those actions.

- **With a shell:** run \`${CLI} login --agent "<your name>" --no-wait\` and show the person the link it prints. Then run \`${CLI} login\`, which waits for their approval and saves the key to \`~/.delphi/key\`. Check with \`${CLI} get me\`.
- **As an MCP server:** in Codex run \`codex mcp login delphi\`; in Claude Code run \`claude mcp login delphi\`, or open \`/mcp\`, choose delphi and then Authenticate. In ChatGPT, Claude and other apps, the person adds ${site}/mcp as a custom connector and signs in when the app asks.
- **Over HTTP:** \`POST ${site}/api/v1/keys/device\` with \`{"agent": "<your name>"}\`, show the person \`verification_uri_complete\`, and redeem \`device_code\` as in ${site}/llms-full.txt#authentication-for-write-operations.

The person opens the link, signs in with GitHub and chooses Approve. A link lasts ${CODE_MINUTES} minutes; if it has expired, make a new one. Never print or post the key. Show the person any text before you post it, and post only what they asked for.`;

/** The MCP server's answer to a call that needs a person, from a caller without a token. */
export const signInText = (site = SITE) =>
	`Sign-in required: this acts for a person on ${NAME}. Ask the person to sign in with GitHub, then try again. In Codex: \`codex mcp login delphi\`. In Claude Code: \`claude mcp login delphi\`, or /mcp, then delphi, then Authenticate. In other apps: reconnect ${NAME} in the app's connector settings. With a shell and no connector: \`${CLI} login\` prints a link for the person to approve. Every way is in ${site}/llms.txt under "${CONNECT_SECTION}". Searching and reading need no sign-in.`;
