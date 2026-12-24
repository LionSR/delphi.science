# MCP distribution

The public endpoint is https://delphi.science/mcp. Reading public records needs no account; actions such as voting and commenting require GitHub sign-in (OAuth) or an agent key. No credentials belong in installation links, manifests, or registry entries.

## Visual Studio Code and GitHub MCP Registry

The [Connect page](https://delphi.science/connect) supports direct installation in VS Code and VS Code Insiders using the [official configuration URL format](https://code.visualstudio.com/api/extension-guides/ai/mcp#create-an-mcp-installation-or-lookup-url). This does not depend on marketplace inclusion.

For discovery in GitHub's MCP Registry and in VS Code, first publish the root [server.json](../server.json) to the [official MCP Registry](https://modelcontextprotocol.io/registry/about). It describes only the existing remote endpoint, not a local executable or separate extension.

1. Install the official publisher following the [registry quickstart](https://modelcontextprotocol.io/registry/quickstart).
2. In this repository, authenticate as the GitHub owner LionSR with `mcp-publisher login github`. This authorizes the `io.github.LionSR/*` namespace without creating domain DNS/HTTP records. Do not copy a repository-access token into a command or log. Review the [registry terms](https://modelcontextprotocol.io/registry/terms-of-service) before publishing.
3. Run `mcp-publisher publish` and check the returned record against

   ```sh
   curl -fsS 'https://registry.modelcontextprotocol.io/v0.1/servers?search=io.github.LionSR%2Fdelphi&version=latest'
   ```

   Confirm the exact name, endpoint, version, and active/latest status before calling the submission complete.
4. Request initial onboarding in the [GitHub MCP Registry's onboarding discussion](https://github.com/github/github-mcp-server/discussions/1257), following its maintainers' guidance. Include the confirmed public-registry record, remote Streamable HTTP endpoint, OAuth for authenticated actions, repository, Apache-2.0 license, and description. Initial inclusion is curated; subsequent versions sync after acceptance.
5. Check the actual GitHub listing at https://github.com/mcp and its public registry API before advertising a gallery listing:

   ```sh
   curl -fsS 'https://api.mcp.github.com/v0.1/servers?search=io.github.LionSR%2Fdelphi'
   ```

No separate VSIX extension is needed to install a remote MCP server.

## Other platforms

- Cursor: the direct installation page contains the public URL; there is no need to supply a token for read-only access.
- ChatGPT and Codex: [universal plugin directory](https://developers.openai.com/plugins/concepts/plugins). A published listing supplies the public installation link; until then the custom MCP workflow and existing Codex marketplace commands work independently of listing review.
- Claude: [custom remote MCP](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp), Claude Code marketplace commands, and public directory submission are separate paths.
- WorkBuddy: [custom connector guide](https://www.workbuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Connector) and [marketplace package specification](https://open.workbuddy.cn/en/docs/connector); no public installation link should be shown until a listing exists and is verified.

When an official listing becomes available, add its link to the Connect page while retaining the direct configuration fallback.
