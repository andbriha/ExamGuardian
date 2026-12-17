# ExamGuardian product and documentation site

Astro/MDX documentation for the actual system, with task-oriented entry points:

- `/` introduces the product with an interactive teacher panel preview.
- `/tutorials` links illustrated tasks to the matching guide sections.
- `/start`: dev/production setup, native client, operations, and troubleshooting.
- `/guide`: examiner workflow from participant setup to review.
- `/dev`: service responsibilities and data flow.
- `/docs`: documentation map, component reference, and validation boundaries.

## GitHub Pages

The [public site](https://andbriha.github.io/ExamGuardian/) is built by the documentation job in `.github/workflows/verify.yml`. Every push to `main` (including a merged pull request) publishes only `web-site/dist/` after the documentation checks pass. Other branches and pull requests run checks without deploying. In the repository settings, keep **Pages → Build and deployment → Source** set to **GitHub Actions**.

To test the project URL locally, run these commands in `web-site/` with Node.js 24 and PowerShell.

```powershell
npm ci
$env:DOCS_BASE = '/ExamGuardian'
npm run check:docs
npm run preview
```

Open the preview under `/ExamGuardian/`. Unset `DOCS_BASE` for the usual root URL. Write internal links from the site root, such as `/docs/first-run`. Astro prefixes generated bundles and the build script adjusts authored URLs and redirects. Use `npm run build` for distributable output.

## Supporting references

The [code map](reference/code-map.md), [performance measurements](reference/performance.md), [desk camera tests](reference/desk-camera.md) and [GPU deployment notes](reference/gpu-hosting.md) use GitHub Markdown so their source links follow the checked-out revision. Published guide pages live in `src/pages/`.

## Publish a tutorial

Lessons appear in list order. Set `tab` to include a screenshot in the homepage tour. Use a 1366-pixel-wide screenshot and specify its actual `height` in pixels. Omit `tab` to keep a lesson on the tutorials page only.

Edit the matching lesson in [src/data/tutorials.ts](src/data/tutorials.ts). Set its optional `youtubeId` to the 11-character video ID from a published YouTube link. Leave the property out until the recording is public. Run `npm run check:docs` and open the link in a signed-out browser to verify that the video is available. The site links directly to YouTube and loads no third-party player or thumbnails.

Use fictional students and a disposable exam for recordings. Keep real account credentials, personal photos, grades and evidence out of public material. Update the written guide alongside the video so readers can complete the same task without watching it.

## Work locally

The repository launcher `./run.ps1` starts documentation as part of the dev environment. Use the printed docs URL; the port is saved in `.env.dev`. Source edits reload automatically.

For documentation-only work, use Node satisfying `package.json` (the Docker image uses Node 24). From this directory:

```powershell
npm.cmd ci
npm.cmd run dev -- --background
npm.cmd run astro -- dev status
npm.cmd run astro -- dev stop
```

## Validate

```powershell
npm.cmd run build
npm.cmd run check:diagrams
```

The static output is `dist/`. Check new routes, internal links/anchors, and narrow-screen layout before publishing. Production application startup does not serve this documentation site.

Navigation groups live in `src/data/navigation.ts`; both the documentation map and sidebar use them. Use `DocsLayout.astro` for reference and task pages, and `Layout.astro` for the overview. Preserve public routes when moving content.

Confirm operational commands against `run.ps1`, `scripts/Start-Environment.ps1`, and the Compose overlays. Keep current behavior separate from planned features and recorded validation. Do not document fixed local ports or secrets from a workstation's environment files.
