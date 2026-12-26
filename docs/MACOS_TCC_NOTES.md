# macOS file access and iCloud placeholders

## Two failure modes that look alike

A Python or shell LaunchAgent may successfully spawn `/usr/bin/open` while Preview reports Cocoa error 257 or Word asks the user to grant file access. A zero process exit status only describes the handoff. The destination may still fail to access the URL.

[Foundation's file-read permission error](https://developer.apple.com/documentation/foundation/nsfilereadnopermissionerror-swift.var) is not a diagnosis of TCC by itself. Check ordinary permissions, ACLs, the destination's sandbox and the file provider as well. Word can show its own access UI. Neither symptom identifies a single cause without a trace.

macOS Transparency, Consent and Control (TCC) considers the code responsible for an operation. Launching a script from Terminal and starting the same script under launchd can produce different attribution. A script, an interpreter, a command-line opener and a receiving app are distinct actors. Do not assume a permission granted interactively to Terminal follows a background job. Apple discusses [responsible code attribution](https://developer.apple.com/forums/thread/702907).

An iCloud directory entry may also exist while its bytes are absent. A successful metadata lookup or a readable permission bit alone does not mean a document is ready for the destination. Waiting for data and handling permission denial are separate requirements.

## What this helper changes

1. The per-user Aqua LaunchAgent starts the executable inside a signed application bundle. The app runs an AppKit event loop and uses a single bundle identifier. `LSUIElement` keeps the agent out of the Dock. This flag grants no access privileges.
2. The install probe checks an ordinary file with the same binary. It uses metadata, including a no-follow extended attribute query. A generated sample additionally tests create access. A successful probe does not prove another app can read the document. Allow iCloud Drive and pasteboard access if prompted. Neither Full Disk Access nor Finder Automation is requested.
3. The receiver uses `NSWorkspace.open` on the main queue for the default application, or targets Finder for folders. It uses [activateFileViewerSelecting](https://developer.apple.com/documentation/appkit/nsworkspace/activatefileviewerselecting(_:)) for reveal. It never scripts Finder. The sender's explicit local buttons are separate and still invoke the system opener on the sender.
4. A successful completion means Launch Services accepted the request. It cannot attest to Preview rendering a page or Word completing its own checks. Test a representative PDF and Office document after installation.

## Materialization and identity

For regular files the helper checks the Darwin `SF_DATALESS` bit (`0x40000000`) and Foundation's ubiquitous downloading status. If data is absent or status is non-current, it calls [startDownloadingUbiquitousItem](https://developer.apple.com/documentation/foundation/filemanager/startdownloadingubiquitousitem(at:)), polls the flag with a monotonic eight-second budget and coordinates a read with `NSFileCoordinator` and `.withoutChanges`. Cancellation is best effort. System calls can outlast that budget. The coordination URL must match. This is a local readability check, not a guarantee that another Mac has finished uploading its newest version.

The helper rejects links in the root chain and inspects each requested component with `lstat` and URL resource keys. It compares the canonical path, device and inode after materialization and again just before opening. A replacement, changed type, newly forbidden path, timeout or still-dataless file aborts the operation. If the provider replaced the inode legitimately, request the file again. Reveal revalidates identity but skips the download path. Finder may still fetch metadata or thumbnails.

These checks reduce time-of-check/time-of-use exposure. The final API takes a URL, so they cannot eliminate a change after the last check or detect an in-place edit. File extensions are not content verification. Trust the synced tree and default apps.

## Why keep the signed bundle

The installer prefers a valid Apple development or Developer ID Application identity. Without one it passes a stable identifier to ad-hoc signing. A fixed identifier alone cannot give a newly compiled ad-hoc binary a stable code identity. See [Apple's code signing guidance](https://developer.apple.com/forums/thread/739988).

Before rebuilding, the installer compares SHA-256 of the source and generated Info.plist, checks the installed plist and runs `codesign --verify --strict`. On a hit, it reuses the very same bundle without querying certificates, compiling or signing again. This avoids unnecessary identity changes. It does not guarantee permanent grants, authenticate a publisher, or protect against an attacker with write access to the account. A source update, OS change or privacy reset can require renewed consent.

## Isolating a failure

Run `python3 helper/install.py status`, then `python3 helper/install.py smoke --sample 'Reports/Example.pdf'`. Inspect the receiving Mac and the event log under `~/Library/Application Support/iCloudRemoteOpen/`.

| Event | Next check |
| --- | --- |
| `clipboard-denied` | Review pasteboard permission for the helper and restart it. |
| `file-permission-denied` | Check iCloud Drive access, file ownership and destination permissions. |
| `rejected` or `rejected-or-unavailable` | Check the exact path, exclusions, flags, extension and sync status. |
| `download-timeout` | Download in Finder, wait for sync, then retry. |
| `open-failed` | Check the default application and try opening the same file in Finder. |
| `open-ok` or `reveal-ok` | The request was dispatched. Inspect the destination UI for further errors. |

No event after copying usually points to transport, startup timing, deduplication or clipboard permission. Compare with a token copied directly on the receiver. Do not share clipboard contents or document paths in public bug reports.
