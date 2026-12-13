# Installation and supported provider routes

Use Windows Command Prompt and `conda activate torment`. The acceptance evidence
records the exact local package versions; it is not a fresh installation proof
for every operating system. Keep credentials and character homes outside source
control and outside publication packages. No model weights or credentials are
included. Do not modify an established environment just to test a local GPU model.

For a fresh environment, install the repository's declared Python requirements
and the optional packages for the selected route. The tested memory embedder is
`BAAI/bge-small-en-v1.5` on **CPU**, using `sentence-transformers`; cache its weights
before offline daily chat. Claude uses the `anthropic` SDK and the operator's
`ANTHROPIC_API_KEY` environment variable. A `.env` file is not universally loaded
by every launcher; export the variable in the launching shell or use the documented
loader for that specific application. Never paste a key into a creator export.

```bat
conda activate torment
python -m pip install -r requirements.txt
python -m pip install sentence-transformers anthropic python-dotenv
```

The commands are setup instructions, not commands executed against the operator's
environment during acceptance. CPU embedding and language inference are separate:
Claude runs remotely. A local LLM can use its own GPU/environment independently.

| Route | Implementation status | This release's qualification |
|---|---|---|
| CPU BGE + Claude | Native creator/provider path | Actual Solo/Hive calls and restart in both repositories |
| OpenAI / explicit compatible endpoint, including OpenRouter | Existing selected SDK/endpoint route | Not a new live qualification in stage 8; provider/model availability and credentials are external |
| Ollama | Existing local compatible endpoint | Not newly model-qualified; no silent substitution |
| Local Qwen worker | Existing separate local route/environment | Conversation/calibration limitations retained; not the reference provider |
| Windows recognition/synthesis | Explicit local speech adapter | Installed recognizer/voice and actual device smoke; not all language packs |
| Local/external HTTP speech | Explicit compatible transport | Prior accepted local TCP evidence retained; no fallback |
| Whisper / Edge / Voicebox | Optional adapters/dependencies | Only previously documented qualifications; availability is not assumed |

Install `voice_client/requirements_communication.txt` (under `character_runtime/`
in Nornweave) for optional audio. Recognition and synthesis have separate choices.
Read the communication manual for endpoint formats, installed voices and missing
dependencies. Select an explicit provider rather than expecting default speech.

## Start the maintained application

From this repository root (the local development copy calls it
`TORMENT-fabric_v2/torment_fabric`), open
`start/torment_character_creator.html`. Use its native Solo or Hive export and a
documented identity/provider. Save the generated Genesis request, intent/profile,
policy request and complete generated Python client outside the checkout.

Follow the export's exact offline Genesis and policy-qualification commands.
Only after those succeed, load the same exported environment and profile and run:

```bat
python -m torment_service
```

In a second `torment` shell run the exported Solo or Hive Python client against
that listener. These are the qualified TCP applications; no Nornweave home loader
or kernel is substituted. On normal restart reuse the same root, profile,
environment and durable client state; do not rerun Genesis as a replacement for
continuation. The actual generated client supports independent communication
settings and `/reflect` commands when selected. Hive uses `/switch` for ownership.
Native Genesis is deliberate offline setup, not a general import of old homes.

## Recovery and maintenance

Use the same home, profile and client state on restart. Do not reinitialize an
existing identity to fix a crash. Read [the operating guide](RELEASE_OPERATING_GUIDE.md)
and its repository-specific recovery/storage links before any explicit migration.
See [known release limits](RELEASE_LIMITATIONS.md). The repair programme is complete within its accepted scope; publication was
authorized by Zen on 13 December 2026. No operator data has been migrated.
