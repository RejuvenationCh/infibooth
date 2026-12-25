# Typography assets

Vendored fonts for the InfiBooth v2 mockups (2026-11-03). Three families, ten
static faces, SIL Open Font License 1.1. Everything here is local so the
mockups render identically offline and inside the screenshot harness
(`../tools/render.sh`).

| Family | Weights | Faces | CSS family name |
| --- | --- | --- | --- |
| Barlow Condensed | 400 / 500 / 600 / 700 | 4 | `"Barlow Condensed"` |
| Barlow | 400 / 500 / 600 | 3 | `"Barlow"` |
| IBM Plex Mono | 400 / 500 / 600 | 3 | `"IBM Plex Mono"` |

Barlow Condensed is the display/heading voice, Barlow the body/UI voice, and
IBM Plex Mono carries numerals, timestamps, file sizes, camera telemetry and
keyboard hints.

## Files

| File | Family | Weight | Style |
| --- | --- | --- | --- |
| `BarlowCondensed-Regular.ttf` | Barlow Condensed | 400 | Regular |
| `BarlowCondensed-Medium.ttf` | Barlow Condensed | 500 | Medium |
| `BarlowCondensed-SemiBold.ttf` | Barlow Condensed | 600 | SemiBold |
| `BarlowCondensed-Bold.ttf` | Barlow Condensed | 700 | Bold |
| `Barlow-Regular.ttf` | Barlow | 400 | Regular |
| `Barlow-Medium.ttf` | Barlow | 500 | Medium |
| `Barlow-SemiBold.ttf` | Barlow | 600 | SemiBold |
| `IBMPlexMono-Regular.ttf` | IBM Plex Mono | 400 | Regular |
| `IBMPlexMono-Medium.ttf` | IBM Plex Mono | 500 | Medium |
| `IBMPlexMono-SemiBold.ttf` | IBM Plex Mono | 600 | SemiBold |

All ten are static TrueType (not variable fonts), so `font-weight` picks the
intended instance exactly. No files were renamed, subset or otherwise
modified — the checksums below are the upstream bytes.

```
f8906f762cb73dca441da034bc363b2d8e2e68bc10d5c05e58717646c20cc4b4  Barlow-Medium.ttf
95aa02c7c43096e0dd44d787ba6216864a67157e402adab59b35572e0c1577ea  Barlow-Regular.ttf
86577cb32f8abe3673db53ca0f4221e6856751a4f6730c867e00f720f8bb1fc5  Barlow-SemiBold.ttf
e476562ec9c1e16cf16475895b511f08c804f438cc9a9f80a44ea50a0eeb5b65  BarlowCondensed-Bold.ttf
262bd143292ce479ee0cd09a42b47ab173fca8e9c6eb5ed0b5c8a845bc371d17  BarlowCondensed-Medium.ttf
583cec5da3b84bc4dc7c9c72e2a565c94d34e431518b19d7e250b7830ad5f996  BarlowCondensed-Regular.ttf
7b619d14bc2327509a9ef32b0890f709626f7ecc9ff61191c2a4314c5499d2d9  BarlowCondensed-SemiBold.ttf
a9b4c49bb299e05b5f6c481e7fb5e78943d2793249a0c8874ab574a2d1ea6755  IBMPlexMono-Medium.ttf
6a3412f058c7d8dfd9170c41e85ade48e5156ecb89356110ca57a0a27734af46  IBMPlexMono-Regular.ttf
d3c38e55c78f5b0f28009fddba4834ec503278936a5986032424c9bd2d23aa46  IBMPlexMono-SemiBold.ttf
186d750eb496a4c17a76385f82be6aea2ac1cf2de074a811d63786cf374ea73f  licenses/Barlow-OFL.txt
7e6b2818edbd8f6a01ae80641cc8f16a51080d08fb4e532be3a0b6f74adb07da  licenses/IBMPlexMono-OFL.txt
```

## Provenance

All files downloaded 2026-11-03 from the Google Fonts repository, which mirrors
the upstream releases:

- `https://raw.githubusercontent.com/google/fonts/main/ofl/barlow/Barlow-Regular.ttf`
- `https://raw.githubusercontent.com/google/fonts/main/ofl/barlow/Barlow-Medium.ttf`
- `https://raw.githubusercontent.com/google/fonts/main/ofl/barlow/Barlow-SemiBold.ttf`
- `https://raw.githubusercontent.com/google/fonts/main/ofl/barlowcondensed/BarlowCondensed-Regular.ttf`
- `https://raw.githubusercontent.com/google/fonts/main/ofl/barlowcondensed/BarlowCondensed-Medium.ttf`
- `https://raw.githubusercontent.com/google/fonts/main/ofl/barlowcondensed/BarlowCondensed-SemiBold.ttf`
- `https://raw.githubusercontent.com/google/fonts/main/ofl/barlowcondensed/BarlowCondensed-Bold.ttf`
- `https://raw.githubusercontent.com/google/fonts/main/ofl/ibmplexmono/IBMPlexMono-Regular.ttf`
- `https://raw.githubusercontent.com/google/fonts/main/ofl/ibmplexmono/IBMPlexMono-Medium.ttf`
- `https://raw.githubusercontent.com/google/fonts/main/ofl/ibmplexmono/IBMPlexMono-SemiBold.ttf`
- `https://raw.githubusercontent.com/google/fonts/main/ofl/barlow/OFL.txt`
- `https://raw.githubusercontent.com/google/fonts/main/ofl/ibmplexmono/OFL.txt`

## Licenses

Both families are licensed under the **SIL Open Font License, Version 1.1**
(full texts in `licenses/`):

- `licenses/Barlow-OFL.txt` — Copyright 2017 The Barlow Project Authors
  (https://github.com/jpt/barlow). Applies to the three Barlow and four Barlow
  Condensed files.
- `licenses/IBMPlexMono-OFL.txt` — Copyright © 2017 IBM Corp. with Reserved
  Font Name "Plex". Applies to the three IBM Plex Mono files.

The OFL permits bundling and redistribution with software, including
commercial products, provided the license text travels with the fonts, the
fonts are not sold by themselves, and any modified version is renamed.
Nothing here is modified; the reserved name "Plex" is untouched. Attribution:
Barlow Project Authors (Barlow, Barlow Condensed), IBM Corp. (IBM Plex Mono).

## Usage

Link the stylesheet with a path relative to the HTML file. From a page in
`screens-src/` that is:

```html
<link rel="stylesheet" href="../assets/fonts/fonts.css">
```

Then use the CSS family names directly:

```css
.display { font-family: "Barlow Condensed", sans-serif; font-weight: 600; }
.body    { font-family: "Barlow", sans-serif;            font-weight: 400; }
.mono    { font-family: "IBM Plex Mono", monospace;      font-weight: 500;
           font-variant-numeric: tabular-nums; }
```

`fonts.css` declares every face with `font-display: block`. That is
deliberate: a screenshot must wait the (already local, instant) font load
rather than capture a fallback face. Do not switch it to `swap` for mockups.

## Verification

```bash
cd docs/design/ui-v2-2026-11-03/assets/fonts
file *.ttf | grep -c "TrueType Font data"   # 10
fc-scan --format '%{family} %{style} %{weight}\n' *.ttf
shasum -a 256 *.ttf licenses/*.txt
```

`file` reports all ten as `TrueType Font data, digitally signed`; `fc-scan`
reports exactly the family/weight pairs in the table above (fontconfig weights
80/100/180/200 for 400/500/600/700). The probe page
`../tools/probe.html` renders all ten faces side by side in one screenshot —
see `../tools/probe-out/probe-1024.png` for the last verified capture.

`../tools/selftest.sh` re-checks the fonts, the licenses and the browser in one
command.
