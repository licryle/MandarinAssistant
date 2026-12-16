# Mandarin Assistant HSK Widget [<img height="35" alt="Get It on Google Play" src="https://github.com/user-attachments/assets/735a8e12-def8-4d40-b385-ef5b3dfa2b1f" />](https://play.google.com/store/apps/details?id=fr.berliat.hskwidget) [<img height="35" alt="Get it on the App Store" src="https://github.com/user-attachments/assets/3a0d4d2d-67f1-48ad-9698-1998e5f38a69" />](https://apps.apple.com/us/app/mandarin-assistant-hsk-widget/id6801617407)

<img width="4312" height="1420" alt="App Overview" src="https://github.com/user-attachments/assets/83b0f3f0-5f5d-49d7-98b3-c0ad8b93b3ad" />

**Mandarin Assistant** is an all-in-one toolbox for learning Mandarin.
- Consult the dictionary and annotate words  
- Expand your dictionary with custom entries (grammar points, trendy new words, or example sentences)  
- Create lists of words  
- Display a widget on your home screen to reinforce learning at each screen unlock  
- Sync your lists with Anki for spaced repetition learning  
- Use OCR to study new words or texts  

**Mandarin Assistant makes it efficient and easy to track your learned words and reinforce learning along the way!**

## Key Use Cases

- Hear a word? Search by **Pinyin** and *Heart* it with your notes  
- See a text? Use **character recognition (OCR)** and Heart new words with your notes  
- Want to prepare for a conversation? Create a list and add all the words you need in advance  
- Want to study at every unlock? Place a widget on your phone’s home screen showing your Hearted words — an efficient way to review Mandarin words multiple times a day through passive exposure  
- Studying for a test? Create a list of words, activate **Anki sync**, and review flashcards in Anki  
- Not sure what word to use? Focus on your annotated (Hearted) words  
- Already at an intermediate level? Flip definitions to **HSK3** instead of English  

## Licenses

License: GNU GPLv3.
In a nutshell, you can do whatever you want with it, but must display credit for the work and use the same license downstream, meaning your work must also be open sourced.

This project uses the awesome projects of:
- Full CN-EN from CC-CEDICT list from https://www.mdbg.net/chinese/
- CN-FR from CFDICT list from https://chine.in/mandarin/dictionnaire/CFDICT/ (partial dict of 56k entries)
- The rest of the CN-FR dictionary is generated using Qwen2.5 7b - Q4_K_M LLM from Alibaba to have the same coverage of entries as CC-CEDICT
- HSK list from https://github.com/krmanik/HSK-3.0
- Words popularity in Chinese comes from the Beijing Language and Culture University at http://bcc.blcu.edu.cn/
- Words metadata in Chinese (BETA!) was generated using Yi 1.5 6B - Q6_K LLM from 01.AI.
- Words collocations in Chinese (BETA!) was generated using Qwen2.5 7b - Q4_K_M LLM from Alibaba.

---

**Currently supports Simplified Chinese and English only.**

## Editing the website

The marketing site (mandarinassistant.com) is generated from a single bilingual
source: `site/template.html` + `site/content/i18n.yaml` (English and French).
Never edit `site/public/` — it is a generated build artifact (gitignored). See
`site/design.md` for the pipeline design.

### Skills

Four OpenCode skills live in `site/.opencode/skills/` (registered via
`opencode.json` so they are discovered from the repo root) and guide the agent
through the common workflows — just ask in plain language:

| Skill | Ask like… | What it does |
| --- | --- | --- |
| `site-content-edit` | "Change the FAQ answer about pricing…" | Text-only edits in `site/content/i18n.yaml` (both EN and FR), then regenerate and verify |
| `site-design-edit` | "Make the download buttons bigger…" | Layout/CSS changes in `site/template.html` and `site/assets/`, iterated with previews |
| `site-preview` | "Preview the site" | Regenerates `site/public/` and serves it at `http://localhost:8000` (EN at `/`, FR at `/fr/`) |
| `site-publish` | "Publish the site" | Commits with all checks green, then pushes to `v5-multi-lingual`, which triggers the GitHub Pages deploy |

### Manual pipeline

If you prefer running the commands yourself (inside `nix develop`, or with
direnv active):

```sh
python3 site/scripts/generate.py   # regenerate site/public/
python3 site/scripts/check.py      # validate content parity, SEO tags, HTML balance
python3 -m pytest site/tests -q    # site pipeline test suite
```

A pre-commit hook runs `check.py` + pytest automatically whenever `site/` files
are staged. Pushing to `v5-multi-lingual` deploys to production — never push
work in progress to that branch.

