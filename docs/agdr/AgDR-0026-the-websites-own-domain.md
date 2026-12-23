---
id: AgDR-0026
timestamp: 2026-12-23T04:36:55Z
agent: claude-code
model: claude-opus-5-6
trigger: user-prompt
status: executed
---

# The website at sedjem.app, still on GitHub Pages, with one host for its counts

> In the context of the website's move to its own domain, facing a choice of host, of address and of how the counts go through the switch, I decided to keep GitHub Pages as the host with Cloudflare for DNS only, to use the bare domain `sedjem.app` as the address, and to keep one host in the counts, to achieve a short address with no new service between a visitor and the pages, accepting that visits are not counted between the change of the Pages setting and the publication of this change.

## Context

- Issue [#206](https://github.com/MohammedEl-sayedAhmed/sedjem/issues/206). The website was at a github.io address,
  under the path `/sedjem/`.
- `site/build.py` has the address once, in `URL`. The path of the 404 page's files (`BASE`) and the host that the
  counts are sent from (`COUNTS_HOST`) follow from it.
- `site/counts.js` sends a count only when the page's host is the one the build names.
- [ADR 12](../adr/0012-website-static-bilingual-on-github-pages.md) chose GitHub Pages for the website.

## Options Considered

| Option | Pros | Cons |
|--------|------|------|
| Host: GitHub Pages, with Cloudflare for DNS only | The workflow stays as it is; Cloudflare doesn't carry the visits; the old address redirects | The domain needs `A` and `AAAA` records for GitHub's servers |
| Host: GitHub Pages behind Cloudflare's proxy | Cloudflare's cache | Cloudflare sees each visit; the proxy can stop GitHub's certificate |
| Host: Cloudflare Pages | DNS and host in one place | A new workflow, a new secret, and a redirect to make for the old address |
| Address: `sedjem.app`, and `www` redirects to it | Short; the name people type | An apex can't have a plain `CNAME` record, so it needs the addresses |
| Address: `www.sedjem.app` | One `CNAME` record is enough | Longer, with nothing gained |
| Counts: one host | One value, which follows from `URL`; `counts.js` doesn't change | Visits during the switch are not counted |
| Counts: both hosts for a time | No gap in the counts | A change to `counts.js`, and a second pull request to take it out |

## Decision

Chosen: GitHub Pages with DNS only at Cloudflare, the bare domain, and one host for the counts, because the move then
changes one constant, no other service sees the visits, and the gap in the counts ends when it is published.

- The custom domain is set in the repository's Pages settings. There is no `CNAME` file, since GitHub ignores it for
  a site that a workflow publishes.
- The old release notes keep the old address, which redirects.

## Consequences

- This change is merged only once `https://sedjem.app/` answers. Before that, the pages would name an address that
  doesn't work.
- After the setting changes, GitHub makes the certificate, which can take up to an hour. Until then browsers can't
  open the site, from the old address either, since it redirects. So the setting changes late in the evening.
- From the change of the setting until this change is published, no visit is counted, and the home links on the 404
  page lead to a missing address.
- Every DNS record stays "DNS only". With the proxy on, the sentence about Cloudflare in
  [the privacy policy](../privacy.md#the-website) would no longer be true.
- The domain has to be renewed: if it ends, the old address redirects to a dead one.

## Artifacts

- `site/build.py` (`URL`), `docs/privacy.md`, `.github/workflows/pages.yml`.
- Tests: `tests/test_site.py` (`test_the_site_is_at_its_own_domain`,
  `test_the_old_address_is_only_in_old_release_notes`), `tests/test_ui_site.py`.
- Issue [#206](https://github.com/MohammedEl-sayedAhmed/sedjem/issues/206).
