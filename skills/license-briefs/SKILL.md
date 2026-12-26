---
name: license-briefs
description: "License guide: CC0 vs CC BY, attribution requirements, commercial use, ND/SA/NC rules — which license filter value to pass to find_images or find_audio."
---

# License briefs (plain language, not legal advice)

## License filter values

`find_images`, `image_roulette` and `find_audio` take **one** `license` value
per call: `all`, `cc` (default: all Creative Commons), `cc0`, `pdm`, `by`,
`by-sa`, `by-nc`, `by-nc-sa`, `by-nd`, `by-nc-nd`.

- `cc0` and `by` are **distinct** licenses — pass `license='cc0'` or
  `license='by'`, never `license='cc0,by'`.
- `cc0` = no attribution required; `by` = attribution REQUIRED; `pdm` = public
  domain mark (same obligations as CC0).
- Unsure? Start with `license='cc'` and read each row's `credit_note`.

| License | Credit? | Commercial? | Modifications? | When to pick |
|---|---|---|---|---|
| CC0 | not required (nice) | yes | yes | Blog heroes, product surfaces, "just let me use it" |
| PDM (Public Domain Mark) | not required | yes | yes | Same as CC0; work already public domain |
| CC BY | REQUIRED | yes | yes (credit + link to license) | Default for most projects |
| CC BY-SA | REQUIRED | yes | yes, but derivatives share alike | Wikis, Wikipedia-adjacent use |
| CC BY-NC | REQUIRED | NO | yes | Personal, editorial, nonprofit only |
| CC BY-NC-SA | REQUIRED | NO | yes, share alike | Non-commercial communities |
| CC BY-ND | REQUIRED | yes | NO (no edits/crops that matter) | When the image is used untouched |
| CC BY-NC-ND | REQUIRED | NO | NO | Most restricted; rarely the right pick |

## Practical rules for agents

1. User says "commercial use" or "client work" → exclude NC licenses (pass
   `license='by'` or `'cc0'`, or filter results).
2. User says "no attribution" or "social media image dump" → `license='cc0'`
   (or `pdm`).
3. User will crop/edit → exclude ND.
4. Any SA license taints the derivative's license — say so before the user
   builds on it.
5. When unsure, surface the `license_url` and let the human decide.
