# Original TORMENT communication transport

The new shared modules are identical to Nornweave's speech transport. They contain no character mathematics, prompt or memory engine. The original legacy voice demonstration remains unchanged.

`python -m voice_client.native_voice --communication-config C:/path/communication.json --mode voice` wraps this repository's existing `examples/lived_use_chat.py`, including its documented A0 Eira qualification, preflight, provider, memory ordering and limitations. It is not a general Nornweave character adapter and does not import Nornweave recovery machinery. Forward the original client's arguments after transport options. Install `voice_client/requirements_communication.txt` for optional audio dependencies.

Shared transport was qualified with real installed Windows speech, actual device playback/concurrent capture, and an explicit HTTP speech endpoint. Full original A0 CPU BGE/Claude operation and generic original character/Hive creator wiring remain pending; do not infer them from Nornweave's Researcher/Builder verification.

Defaults: text ON; voice ON in voice mode; listen while speaking ON; duck ON; automatic sound interruption OFF; volume 1 and duck multiplier .25, adjustable. At least text or voice ON. Providers and voices must be explicitly selected. No fallback or AI-directed timing mechanism is active. Native generated replies remain independent of sound playback. Use a headset; no acoustic echo cancellation.

Authoritative settings, privacy boundaries and repository-specific remaining work: [communication manual](C:/TORMENT/torment-nornweave/docs/manual/COMMUNICATION_AND_VOICE.md) and [completion register](C:/TORMENT/torment-nornweave/docs/manual/COMMUNICATION_COMPLETION_REGISTER.md). Evidence/checkpoints: `C:/TORMENT/diagnostics/FUNCTIONAL_16_COMMUNICATION_20261212`.
