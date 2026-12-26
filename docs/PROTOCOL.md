# Clipboard protocol v1

One plain UTF-8 string per request. Copy exactly one line, without a trailing newline.

| Request | Receiver action |
| --- | --- |
| `ICLOUD_OPEN_V1:Reports/Q1 summary.pdf` | Open the file with its default app |
| `ICLOUD_OPEN_V1:Reports` | Open the folder in Finder |
| `ICLOUD_REVEAL_V1:Reports/Q1 summary.pdf` | Select the item in Finder without requesting a download |

The prefix is literal and case-sensitive. Append the path relative to the **root of iCloud Drive**. Use slash separators, literal spaces and Unicode, with no quoting, URL encoding, home expansion or shell evaluation. A sender root override must represent the same directory tree as the receiver root.

The receiver normalizes to NFC and limits paths to 4,096 Unicode scalars. Empty components, dot-prefixed names, `..` anywhere, backslashes, colons, control and formatting characters, and line or paragraph separators are invalid. Exclusions and blocked extensions apply to every component, with compatibility and case folding. The receiver independently checks file type, identity, flags and local policy. See the [helper](../helper/iCloudRemoteOpen.swift) for the exact lists. A sender cannot override these rules.

For example, with an existing file on both Macs, run on the sender

```sh
printf '%s' 'ICLOUD_OPEN_V1:Reports/Q1 summary.pdf' | pbcopy
```

The first clipboard observation at startup never triggers an action. Repeating the same action and normalized path within three seconds has no effect. Open and reveal are independent. Optional prefix aliases map to these same actions. The receiver attempts to restore prior text locally before dispatch. A racing clipboard change can cancel a request.

There is no authentication, acknowledgement, queue guarantee or destination ID. Any writer to a monitored clipboard can trigger an eligible action. A successful copy only confirms a clipboard write. Keep the helper enabled only on intended receivers and use trusted files.
