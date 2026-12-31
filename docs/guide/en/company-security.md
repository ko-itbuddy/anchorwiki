# Company Security Settings by Git Host

The Gungye Wiki program itself does not send your code or knowledge to an external server. However, **the visibility settings of the Git host storing your knowledge base** and **the AI agent endpoint you use to ask questions** must be configured by your organization.

This guide separates what Gungye Wiki enforces locally from what you must lock down on your Git host.

## 1. Local Gungye Wiki Guards vs. What Your Team Must Configure

| Area | Enforced by Gungye Wiki locally | Configured by your org / team |
|---|---|---|
| **Block pushes to public repos** | The `pre-push` hook (`gye push_check`) stops a push of a non-public KB when the remote responds to an anonymous git check (`public`), or when the check fails (`unknown`, including SSL/network errors). | Repos that any signed-in employee can read—such as **GitLab `Internal`**, org-wide read defaults, or broad shared groups—refuse anonymous requests and therefore pass `push_check`. Always use **team/user `Private`** visibility for sensitive KBs. |
| **Sensitive local files** | Pre-tool hooks and rules block reading `.env*`, keys/certs (`*.pem`, `*.key`, `id_rsa*`, `id_ed25519*`), `*secret*`, and `*credential*`, and block direct edits to `dumps/` or `kb.db*`. | Enable host-side secret scanning so credentials already committed to indexed source repos or docs are caught before reaching a KB. |
| **Personal data & allowed lists** | `kb.toml` rules and `gye check` flag unapproved email addresses and personal-data patterns. | Review `visibility` and `[[personal_data.allowed]]` exceptions periodically before sharing a team KB more broadly. |
| **Cross-wiki links (`gye link`)** | Linking to another KB never copies its raw source or private text into yours—only its stable `kb.id` and target state hash. | If the linked KB is more sensitive than yours, restrict peer registration and access to authorized team members only. |
| **AI agent data boundary** | `gye answer`, `gye query`, `gye map`, and `gye check` do not call AI APIs. | When you ask or fill gaps through **Claude Code, Codex, Antigravity, or Gemini CLI**, the question, cited evidence, and opened files go to that AI provider (or your corporate proxy). |

## 2. Protection Matrix by Git Host and AI Endpoint

| Service | Required Visibility Setting | Certs, Network & SSH Notes | Recommended Hardening |
|---|---|---|---|
| **GitHub** (Cloud / Enterprise) | Set repository **Visibility = `Private`** (consider disabling `Public` creation in org settings). `Internal` exposes the repo to the whole enterprise, so avoid it for restricted team KBs. | Standard HTTPS is checked directly via anonymous git probe. For GitHub Enterprise Server with a custom CA, you may need `SSL_CERT_FILE`. | Enable **Secret Scanning + Push Protection**, protect the default branch (PR reviews, no force push), and use minimal-scope fine-grained PATs or deploy keys. |
| **GitLab** (SaaS / Self-Managed) | Set project **Visibility = `Private`**. `Internal` allows every signed-in company user to read the repo and **passes anonymous `push_check`**. Set `Private` as the group default. | On self-managed instances with self-signed certificates, `push_check` may stop with `no secure connection` (`unknown`). Set `SSL_CERT_FILE` to your trusted corporate CA PEM, and register confirmed private internal remotes with `gye push_check --not-public <url>`. | Enable **Secret Detection** (or push rules), protect `main`, and set expiration dates on Project Access Tokens. |
| **Bitbucket** (Cloud / Data Center) | Restrict repository and project permissions to your team and disable broad workspace/global read defaults. | For SSH remotes (`git@host:path`), `push_check` guesses `https://host/path`. On **Bitbucket Data Center**, HTTP clone paths include `/scm/` (or non-standard SSH ports), which can yield `404`/redirect and stop the push as `unknown`. Verify privacy manually, then run `gye push_check --not-public <url>` in your terminal. | Pair with secret scanning hooks/apps, enforce branch permissions (no force push, required reviews), and scope HTTP Access Tokens minimally. |
| **AI Agent Endpoints** (Claude · Codex · Gemini, etc.) | For company code and private KBs, use only accounts/endpoints covered by **no-training / Zero Data Retention / Enterprise** terms. | Behind TLS-inspecting corporate proxies, set `UV_SYSTEM_CERTS=1` (for `uv`), `SSL_CERT_FILE` (for direct downloads), and `NODE_EXTRA_CA_CERTS` (for npm language servers). | Document which company endpoints are approved and prohibit connecting private KBs to personal/free-tier external tools. |

> **Note**: `gye push_check --not-public <url>` requires a person at a terminal; AI agents cannot run it. Only register an address after verifying in an unauthenticated request or private browser window that anonymous access is actually denied.

## 3. Four-Step Team Onboarding Checklist

1. **Lock down the repository first**: Create the team KB repo as `Private` (avoid GitLab `Internal` and Bitbucket global read), protect the default branch, and enable secret scanning.
2. **Keep personal work logs separate**: Store personal work logs and lessons (`@work`) in a separate personal `Private` repository, and promote only team-relevant items into shared KBs.
3. **Configure corporate certs and verify the hook**: Document any required `UV_SYSTEM_CERTS=1`, `SSL_CERT_FILE`, or `NODE_EXTRA_CA_CERTS` variables for your network, and verify the hook with `gye push_check --status --kb <path>`.
4. **Define approved AI endpoints**: Write down allowed corporate AI accounts and restricted repositories in your team instructions, and encourage running zero-AI commands (`gye answer`, `gye query`, `gye check`) first.

For a repository on github.com, Gungye Wiki also asks `api.github.com` whether there is a new commit, with the token of `gh`. [SECURITY.md](../../../SECURITY.md#githubcom에-직접-묻는-요청) says when, and which token.

## 4. Troubleshooting

- If `gye push_check --status --kb <path>` reports that the hook is off or conflicts with an existing `pre-push` hook, keep your existing hook and add the printed single line near the top.
- If a self-signed certificate or Bitbucket Data Center `/scm/` path repeatedly triggers `unknown`, verify first that anonymous access is blocked, then register it with `--not-public` from a human terminal.
- `visibility` in `kb.toml` and `trusted-folders.txt` are always decided and changed by a person, never by an AI agent.
