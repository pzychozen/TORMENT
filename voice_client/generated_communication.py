"""Presentation adapter for original HTML-generated native conversation clients.

The existing Communication transport owns audio. The generated client retains
its complete reply and exact native request independently of presentation.
Only ordinary replies enter deliver(); reflection status stays on its own path.
"""
from contextlib import ExitStack
from pathlib import Path
import os,sys,threading,queue
from .communication_config import load, validate
from .communication import Communication
from .presentation_log import PresentationLog


def add_arguments(parser):
    parser.add_argument('--mode', choices=('text', 'voice'), default='text')
    parser.add_argument('--communication-config', help='Explicit speech transport JSON override')
    parser.add_argument('--presentation-dir', help='Metadata-only presentation receipt directory')


class GeneratedCommunication:
    def __init__(self, settings, options, *, receipt_directory, emit=print,
                 communication_factory=Communication, event=None):
        self.options=options;self.emit=emit;self.event=event
        self.settings=(load(options.communication_config,voice_mode=options.mode=='voice')
                       if options.communication_config else validate(settings,voice_mode=options.mode=='voice'))
        self.directory=options.presentation_dir or receipt_directory
        self.factory=communication_factory;self.stack=None;self.audio=None
        self._prefix=''
        self._console_stop=threading.Event();self._console_thread=None
        self._commands=queue.Queue(maxsize=4)

    def __enter__(self):
        self.stack=ExitStack()
        try:
            receipts=self.stack.enter_context(PresentationLog(self.directory))
            def reported(value):
                receipts(value)
                if self.event:self.event(value)
                if value['event'].endswith(('error','overrun','unavailable')):
                    self.emit('Audio: '+str(value))
            self.audio=self.stack.enter_context(self.factory(self.settings,
                voice_mode=self.options.mode=='voice',event=reported,
                emit=lambda text:self.emit(self._prefix+text)))
            # Only voice mode needs a separate console reader. It can stop sound
            # while the native turn remains synchronous, without touching that
            # turn or its complete reply. Non-console/redirected input is untouched.
            if self.options.mode=='voice' and os.name=='nt' and sys.stdin.isatty():
                self._console_thread=threading.Thread(target=self._console_loop,name='voice-console-controls')
                self._console_thread.start()
                self.stack.callback(self._close_console)
            return self
        except BaseException:
            self.stack.close();raise

    def read(self, prompt):
        if self.options.mode=='text':return input(prompt)
        while True:
            try:return self._commands.get_nowait()
            except queue.Empty:pass
            text=self.audio.next_transcript()
            if text:return text

    def _console_submit(self,text):
        if not text.strip() or self.command(text):return
        try:self._commands.put_nowait(text)
        except queue.Full:self.audio.report('console_input_overrun',reason='bounded_command_queue_full')

    def _console_loop(self):
        import msvcrt
        line=''
        while not self._console_stop.wait(.02):
            if not msvcrt.kbhit():continue
            ch=msvcrt.getwch()
            if ch in ('\x00','\xe0'):
                msvcrt.getwch();continue
            if ch in ('\r','\n'):
                self.emit('');self._console_submit(line);line=''
            elif ch=='\b':
                if line:line=line[:-1];sys.stdout.write('\b \b');sys.stdout.flush()
            elif ch.isprintable():line+=ch;sys.stdout.write(ch);sys.stdout.flush()

    def _close_console(self):
        self._console_stop.set()
        if self._console_thread:self._console_thread.join(1)
        if self._console_thread and self._console_thread.is_alive():raise RuntimeError('Console input worker did not release')

    def command(self, text):
        if text.strip().lower()=='/stop':
            self.audio.interrupt();return True
        return False

    def deliver(self, text, owner, response_id, prefix=''):
        self._prefix=prefix
        return self.audio.deliver(text,owner=owner,response_id=response_id)

    def __exit__(self,*args):
        return self.stack.__exit__(*args)


def main(argv=None):
    """Launch the trusted generated file with the original repository import path."""
    import argparse,runpy
    parser=argparse.ArgumentParser(description=__doc__,add_help=False)
    parser.add_argument('--client',required=True)
    options,remaining=parser.parse_known_args(argv)
    original=sys.argv
    try:
        sys.argv=[str(Path(options.client).resolve()),*remaining]
        ns=runpy.run_path(sys.argv[0],run_name='original_generated_communication_client')
        return ns['main']()
    finally:sys.argv=original


if __name__=='__main__':raise SystemExit(main())
