# SimsCraft Studio — Mods Center (preview)
The existing Studio app opens this bundled workspace from its Mods Center tab.
Both SimSort and ModWatch share the same Mods directory. Tracked mods are
protected from SimSort moves; script groups remain protected. Close the game,
back up saves and Mods, and review all changes before installation.

## Sources
- GitHub: official repository and one matching release asset, SHA-256 required.
- CurseForge: official project and installed file ID, asset-name regex defining
  the chosen variant; an authorized API key is required (session-only or
  CURSEFORGE_API_KEY). Stable newer files only, distribution must be allowed
  and SHA-1 supplied; dependency changes and ambiguous variants are review-only.
- Creator manifest: explicit, public HTTPS JSON endpoint under the creator's
  control, same-host download with SHA-256 and explicit download permission.
  Example: `{"schema":1,"id":"creator.mod","version":"1.2","asset":"Mod.zip","download_url":"https://creator.example/download/Mod.zip","sha256":"<64 hex digits>","allow_auto_download":true,"game_versions":["1.130.10.1020"]}`.
- Mod The Sims, Patreon, The Sims Resource, SimFileShare and other sites:
  register official page, open it, obtain the authorized download in browser,
  use Install local update. There is no scraping, access bypass, or automatic
  version lookup for these manual sources. Numeric versions only.
- Auto-update is off by default; the player opts in per source and invokes
  Check & auto-update opted-in. No background install or background service.

## Recognition & statuses
Import a trusted creator-provided JSON catalog with `mods` array. Each entry
contains `name`, `version`, `provider`, `url`, and `files` mapping exact file
basenames to SHA-256 hashes; include `repo` and `asset` regex for GitHub,
`project` and `asset` for CurseForge, or `manifest` and `manifest_id` for
creator manifests. Only uniquely matching full component groups are registered.
There is no populated global catalog yet. Unmatched files remain unknown.
The game patch comes from GameVersion.txt. Compatibility CSV columns:
`source_url,game_version,status` (compatible, broken, obsolete, updated,
unknown). Only an exact URL and current GameVersion match applies. The
Scarlet's Realm button opens the public compatibility list; the CSV is a
user-supplied report, not a live Scarlet's Realm feed.
Release availability and game compatibility are separate. A newer release
does not prove compatibility; incompatible or obsolete reports require review.

## Safety
Original file names and existing folder positions remain unchanged during
updates. Entire matching groups are staged, checked, backed up outside Mods
and then replaced. Unexpected component names, unsupported archive formats,
missing hashes, changes to installed files, symlinks and traversal are rejected.
A checksum verifies bytes, not trust or malware. Only use trusted sources.
Undo restores unchanged files; file changes or collisions are left alone.
SimSort uses filename/folder clues, not internal DBPF resource classification.
Game process checks are best-effort; close the game and pause cloud sync.

## Development
`python3 -m unittest -v` in this folder. `python3 manager.py` opens the combined
workspace when Python with Tkinter is installed. Native package workflows
bundle the runtime. Tests use dummy files and mocked releases.
