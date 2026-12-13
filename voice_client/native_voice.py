"""Optional audio transport around original TORMENT's existing lived-use client.

No Nornweave home, continuation carrier, reflection endpoint or client is imported.
Forward original lived-use options after the transport options.
"""
import argparse,os
from contextlib import ExitStack
from pathlib import Path
from .communication_config import load
from .communication import Communication
from .presentation_log import PresentationLog


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__,add_help=False)
    parser.add_argument('--communication-config',required=True)
    parser.add_argument('--mode',choices=('voice','text'),default='voice')
    parser.add_argument('--presentation-dir')
    selected,remaining=parser.parse_known_args(argv)
    from examples import lived_use_chat as native
    native.load_dotenv_safely()
    args=native.parse_args(remaining)
    character=native.load_character_spec(args.character_file)
    native.validate_a0_spec(character)
    provider=native.build_provider_from_env()
    run_id=native.new_run_id()
    capture=bool(args.capture or native.is_truthy(native.env_value(os.environ,native.CAPTURE_ENV,'0')))
    recorder=native.make_recorder(capture,run_id)
    session=native.LivedUseSession(torment=native.TormentHttpClient(args.url),provider=provider,
        character=character,recorder=recorder,run_id=run_id,top_k=args.top_k,
        character_file=args.character_file,allow_non_writing_basin=bool(args.allow_non_writing_basin),environ=os.environ)
    with ExitStack() as stack:
        stack.callback(session.close)
        receipts=stack.enter_context(PresentationLog(selected.presentation_dir or (Path(selected.communication_config).resolve().parent/'communication_receipts')))
        def audio_event(e):
            receipts(e)
            if e['event'].endswith(('error','overrun','unavailable')):print('Audio: '+str(e),flush=True)
        audio=stack.enter_context(Communication(load(selected.communication_config,voice_mode=selected.mode=='voice'),
            voice_mode=selected.mode=='voice',emit=lambda t:print(character.character_name+': '+t,flush=True),
            event=audio_event))
        session.preflight(include_thinking_debug=bool(args.thinking_debug))
        print('Original TORMENT native conversation; /stop stops audio. Ctrl+C closes.',flush=True)
        try:
            while True:
                text=audio.next_transcript() if selected.mode=='voice' else input(character.user_name+': ')
                if not text:continue
                if text.strip()=='/stop':audio.interrupt();continue
                command=session.handle_operator_input(text)
                if command is not None:
                    if command.message:print(command.message,flush=True)
                    if command.should_exit:break
                    continue
                result=session.run_turn(text)
                if result.assistant_text is not None:audio.deliver(result.assistant_text,owner=character.agent_id)
                if result.failure_stage:print('Native conversation stage failed: '+result.failure_stage,flush=True)
        except (EOFError,KeyboardInterrupt):pass
    return 0


if __name__=='__main__':raise SystemExit(main())
