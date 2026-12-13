# Original TORMENT native communication

FUNCTIONAL-23 / parity stage 6 connects the existing shared F16 speech transport to original HTML-generated native Solo and Hive. Character context, language generation, source attribution, memory admission and numerical continuation still belong to the original applications. The historical A0 adapter remains separate and unchanged.

## Create and run

Use **Communication and accessibility** in the original creator. Export the normal Researcher/Builder or other existing supported configuration. The complete selection is saved as `torment.communication/1`; the generated Solo client carries `COMMUNICATION`, and Hive carries `CONFIG.communication`. Speech selections do not select the LLM or change character identity.

Run in Command Prompt with `conda activate torment` and the original repository on the Python import path, as for the generated native clients. The host must already be running with its exported profile. The module launcher below runs the actual exported file while retaining the original repository import path; direct `python path/to/client.py` launch requires that repository on `PYTHONPATH`. The optional dependency list is `voice_client/requirements_communication.txt`. Windows recognition/synthesis use the installed Windows models; audio device access requires `sounddevice`. Optional Edge/encoded Voicebox additionally require their listed packages. Whisper is separately optional. No speech provider is chosen or substituted silently.

```bat
python -m voice_client.generated_communication --client C:/path/chat_researcher.py --mode text
python -m voice_client.generated_communication --client C:/path/chat_researcher.py --mode voice
python -m voice_client.generated_communication --client C:/path/hivemind_client.py --mode voice
python -m voice_client.generated_communication --client C:/path/hivemind_client.py --mode voice --agent researcher
```

`--agent` is required in Basic Hive; Window mode retains `/switch`, and Broadcast retains its existing sequential ownership. Optional `--server` selects the same native HTTP endpoint. `--communication-config C:/path/communication.json` overrides transport settings without rewriting a bound export or character home. The creator's **Save communication settings** button exports this JSON. Existing exported scripts are preserved; use regenerated clients for this connection. Do not overwrite a pending old client's working checkpoint or migrate an operator home as part of this upgrade.

| Setting | Established default / meaning |
|---|---|
| Text output | ON |
| Voice output | OFF in text mode, ON in voice mode; explicit ON/OFF overrides |
| Listen while speaking | ON |
| Duck while user speaks | ON |
| Automatically stop sound | OFF |
| Voice volume / ducking level | 1.0 / 0.25; adjustable 0–1 |
| Recognition and synthesis provider | Explicit selection; no implicit provider |

At least one output must remain enabled. Voice-only disables conversational text display; command/status/error information remains available. Typed input with voice output and spoken input with text output are supported independently. Listening remains active while the serial native conversation is generating or writing; this does not imply concurrent character turns.

`/stop` stops sound only. In an interactive Windows voice console, typed `/stop` followed by Enter is handled independently while a native turn is busy. Other typed commands wait for that turn, in a bounded queue. Redirected input does not start a keyboard worker. In text mode, commands use the normal input loop. Ctrl+C closes the session; the existing exact working-state outbox remains authoritative for unfinished writes. No speech is automatically replayed on restart merely because physical playback was incomplete.

## Memory and private thoughts

The full generated reply and exact owner-bound memory request are saved before presentation, using F18/F19/F22 machinery. Display, synthesis, device submission, interruption and failure are separate facts. Muting, ducking or stopping audio does not truncate the native exchange, repeat cognition or force admission. NO_WRITE, reinforcement and creation retain their original meanings. Hive speaker attribution comes from the selected native owner, not from a speech voice or recognition guess.

Only ordinary generated replies enter `GeneratedCommunication.deliver`. Reflection Run/Continue/inspection/export remain on F22's private status path. Trusted model context and native thought retention remain complete. Voluntary expression in ordinary conversation is not rewritten or blocked.

Presentation receipts live under the client working-state directory's `communication/`, or an explicit `--presentation-dir`. They hold identifiers, hashes, timing, gain changes and submitted frames, not another copy of conversations or private thoughts. Device submission does **not** prove a person heard the sound. Recognizer accuracy does not establish speaker identity.

## Implementation and verification

```mermaid
flowchart LR
  C[Creator communication settings] --> A[Generated native Solo or Hive client]
  R[Selected speech recognizer] --> A
  A --> N[Existing native query and selected LLM]
  N --> O[Complete owner-bound reply and durable outbox]
  O --> M[Original native admission]
  O --> P[Shared Communication transport]
  P --> T[Optional exact text]
  P --> S[Selected synthesis and incremental PCM delivery]
```

The creator's `communicationOriginalClient` connects only input/presentation and lifecycle. `voice_client/generated_communication.py` adapts the already installed `Communication`, `communication_config`, `PresentationLog` and speech adapters. Those shared modules remain byte-identical to the accepted F22 baseline. Nornweave runtime is unchanged.

Evidence is in `C:/TORMENT/diagnostics/FUNCTIONAL_23_ORIGINAL_COMMUNICATION_20261212`. The witness uses the actual HTML-generated authorized Researcher/Builder clients, CPU BGE, Claude and local TCP, with separate host/client restarts. Windows recognition receives documented synthesized test utterances; live microphone blocks are measured separately. Ducking and cancellation are explicit fixture actions, not falsely attributed to operator speech. The HTTP speech route is an explicit local server backed by real Windows models, not commercial cloud qualification. Raw ordinary replies and internal reflection evidence are separately preserved.

Optional packages were reused explicitly from the preserved F16 dependency directory for verification; the base Conda environment was not modified. Whisper/Voicebox and commercial external providers are not newly model-qualified. There is no silent fallback.

## Preserved limitations

Native HTTP timeouts remain 30 seconds. Original qualification/storage can exceed that limit; an unconfirmed write retains its exact reply/request for `/retry`, and a reflection uses `/reflect retry`. Do not regenerate to repair an acknowledgement. Stage 7 addresses storage parity separately.

The accepted pre-PREPARED, process-local preparation and physical-delivery acknowledgement limits remain. Language generation returns a complete response before synthesis; acoustic echo cancellation and AI-directed timing remain future work. Use a headset to avoid speaker feedback. The existing activity detector and all native mathematics/settings are unchanged. No unattended thought loop, collective dreaming or compulsory expression is introduced.
