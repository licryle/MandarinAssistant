# Database Generation

This folder contains the scripts and source data required to generate the `Mandarin_Assistant.db` SQLite database used by the application.

## Prerequisites

The easiest way to run the generation script is using [Nix](https://nixos.org/). This ensures you have the correct Python version and all dependencies installed.

If you have `direnv` installed, simply running `direnv allow` in this directory will set up the environment automatically.

Otherwise, you can manually enter the development shell:

```bash
nix develop
```

## Configuration

The script uses an Orchestrator to discover and run data providers.

1.  **Environment Variables**: Configure your settings in `.env` (used by some providers like AI enrichment):
    *   `LLM_API_ENDPOINT`: The URL of your OpenAI-compatible API.
    *   `LLM_MODEL_NAME`: The name of the model to use.
2.  **Schema**: The database structure is driven by the Room export schema located in `crossPlatform/schemas/`.

## Usage

To generate the database, run:

```bash
python3 main.py
```

Optional arguments:
*   `--update`: Triggers the `update()` method on all providers (e.g., to download new source files).
*   `--db <path>`: Specify output database path.
*   `--schema <path>`: Specify the Room schema JSON file.

### How it works

The `Orchestrator` performs the following steps:
1.  **Schema Creation**: Initializes a new SQLite database based on the Room schema.
2.  **Provider Discovery**: Automatically loads providers from the `inputs/` directory.
3.  **Data Assembly**: 
    *   Runs `TABLE` providers (e.g., `0_basedict`) to create primary word entries.
    *   Runs `COLUMN` providers (e.g., `1_HSK`, `2_Popularity`, `3_AiFields1`) to enrich existing entries or populate secondary tables.

## Verification (schema 4 / popularity index)

The Room schema `4.json` declares `index_chinese_word_popularity` on `chinese_word`, and
`Orchestrator.create_database` emits every index declared in the schema JSON — so a
generated database always carries the index that the empty-search fast path requires.

A full offline regeneration was verified on 2026-12-14 (`python3 main.py`, no `--update`):

*   123,198 `chinese_word` rows, 492,230 `word_definition` rows, 11,042 `word_list_entry` rows.
*   Output is identical to the committed `output/Mandarin_Assistant.db` asset: same schema DDL,
    same `room_master_table` identity hash (`b3a353527675fa6d20eb5dfaeb1b2268`), `user_version` 4,
    and identical row counts and content hashes for every table.

Note: the CxDICT `*SuperFull.u8` sources are gitignored (`*.u8`) and absent from a fresh
checkout. They are downloaded from the CxDICT GitHub releases by each language provider's
`update()` (or `main.py --update`). The AI-fields and collocations cache DBs are committed,
so generation runs fully offline once the `.u8` sources are in place.

## Inputs & Providers

Data is managed by modular providers in the `inputs/` directory:

*   **`0_basedict`**: Parses CC-CEDICT (`cedict_ts.u8`) to populate the core `chinese_word` table.
*   **`1_HSK`**: Assigns HSK levels to words and generates system HSK word lists.
*   **`2_Popularity`**: Uses word frequency data (e.g., BCC corpus) to populate the `popularity` field.
*   **`3_AiFields1`**: Enriches words with AI-generated examples, synonyms, and antonyms.
*   **`4_Annotations`**: Imports user-defined annotations from `annotations.csv`.
*   **`5_Collocations`**: Imports AI-generated word collocation (short usage).

## Files Overview

*   `main.py`: The main entry point for database generation.
*   `lib/orchestrator.py`: Logic for database creation and provider execution.
*   `lib/base_provider.py`: Abstract base class and types for data providers.
*   `flake.nix`: Nix flake defining the reproducible development environment.
*   `requirements.txt`: Python dependencies (for non-Nix users).


## License
The base dictionary is [CE-DICT](https://cc-cedict.org/editor/editor.php?handler=Download), which is licensed under a Creative Commons Attribution-ShareAlike 4.0 International License.

This work is licensed under a [Creative Commons Attribution-ShareAlike 4.0 International License](https://creativecommons.org/licenses/by-sa/4.0/).
It more or less means that you are allowed to use this data for both non-commercial and commercial purposes provided that you: mention where you got the data from (attribution) and that in case you improve / add to the data you will share these changes under the same license (share alike).

All sources:
- Full CN-EN from CC-CEDICT list from https://www.mdbg.net/chinese/
- CN-FR from CFDICT list from https://chine.in/mandarin/dictionnaire/CFDICT/ (partial dict of 56k entries)
- The rest of the CN-FR dictionary is generated using Qwen2.5 7b - Q4_K_M LLM from Alibaba to have the same coverage of entries as CC-CEDICT
- HSK list from https://github.com/krmanik/HSK-3.0
- Words popularity in Chinese comes from the Beijing Language and Culture University at http://bcc.blcu.edu.cn/
- Words metadata in Chinese (BETA!) was generated using Yi 1.5 6B - Q6_K LLM from 01.AI.
- Words collocations in Chinese (BETA!) was generated using Qwen2.5 7b - Q4_K_M LLM from Alibaba.