# PS4 Smart Host Sync — KAZANOVA

This project includes a GitHub Actions monitor for three upstream sources:

- `X-F1REBALL-X/ps4-jb` — the AGPL-3.0 host source is mirrored into `.upstream-sync/snapshots/x-f1reball-ps4-jb/` for review. Its upstream `LICENSE` is retained.
- `GamerHack/GamerHack.github.io` — commit changes and firmware references are monitored. The checked repository snapshot has no clear root license file, so its code is not automatically copied or redistributed.
- `GoldHEN/ps4debug` — README support declarations and the latest release are monitored, including an explicit check for firmware 14.04.

## How it runs

- GitHub Actions checks every six hours and can also be started manually from **Actions → PS4 upstream sync monitor → Run workflow**.
- If an upstream commit or PS4Debug release changes, the workflow opens/updates a pull request containing the updated commit metadata, changed-file list, discovered firmware references, and the licensed X-F1REBALL host snapshot.
- The workflow deliberately does not overwrite the live `g2all/` runtime automatically. New exploit chains, payloads, offsets, and cache manifests must be reviewed and tested before being imported into the live host.

## One-time GitHub setup

1. Create a GitHub repository that you own and upload the contents of this project to its default branch.
2. Open **Settings → Actions → General**.
3. Under **Workflow permissions**, enable **Allow GitHub Actions to create and approve pull requests**. Keep the workflow's explicit `contents: write` and `pull-requests: write` permissions.
4. Open **Actions** and run **PS4 upstream sync monitor** once to test it.

No personal access token is needed for the public upstream repositories; the workflow uses the repository-scoped `GITHUB_TOKEN`.

## PS4Debug on firmware 14.04

The 14.04 host currently has its own GoldHEN success flow and does not register a PS4Debug launcher. The bundled `g2all/ps4debug-NG.bin` is documented in this project for the older/14.02 integration; it is not documented as a 14.04 payload. The latest official GoldHEN/ps4debug support list checked during this update lists firmware only through 12.02, not 14.04.

For that reason the 14.04 route is not configured to send the existing binary automatically. Doing so without a payload explicitly supporting 14.04 and a loader tested against the 14.04 chain could fail or destabilize the console. The sync monitor will flag an upstream PS4Debug release that explicitly lists 14.04, but adding a compatible launcher still requires integration with the 14.04 runtime and hardware validation.
