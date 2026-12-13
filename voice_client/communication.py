"""Concurrent audio presentation/input around a caller-owned conversation.

No native writes, retrieval, prompts, automatic language calls or thought display.
"""
from array import array
from copy import deepcopy
import hashlib,math,queue,threading,time,uuid
from .communication_config import validate
from .speech_adapters import recognition,synthesis


class Communication:
    def __init__(self,config,*,voice_mode=False,emit=print,event=None,recognizer=None,synthesizer=None,output_factory=None,input_factory=None):
        self.config=validate(config,voice_mode=voice_mode);self.voice_mode=voice_mode
        self.emit=emit;self.event=event or (lambda v:None)
        self.recognizer=recognizer;self.synthesizer=synthesizer
        self.output_factory=output_factory;self.input_factory=input_factory
        self.closed=threading.Event();self.active_cancel=None;self.playing=threading.Event();self.speaking=False
        self.outputs=queue.Queue(maxsize=4);self.audio=queue.Queue(maxsize=4);self.transcripts=queue.Queue(maxsize=4)
        self.threads=[];self.input_stream=None;self.output_stream=None;self._lock=threading.Lock()
        self._frames=[];self._start=None;self._silence=None;self._capture_lock=threading.Lock()
        self.statistics=dict(capture_blocks=0,concurrent_capture_blocks=0,recognized=0,played_frames=0,utterances=0,overruns=0)
        self.events=[];self.started=False
    def report(self,kind,**value):
        self.event(dict(event=kind,monotonic=time.monotonic(),**value))
    def start(self):
        if self.started:raise RuntimeError('Communication already started')
        self.started=True
        try:
            if self.config['voice_output']:
                if self.synthesizer is None:self.synthesizer=synthesis(self.config['synthesis'])
                self._thread(self._play_loop,'speech-playback')
            if self.voice_mode:
                if self.recognizer is None:self.recognizer=recognition(self.config['recognition'])
                self._thread(self._recognize_loop,'speech-recognition')
                if self.input_factory is None:
                    import sounddevice as sd
                    self.input_factory=sd.RawInputStream
                self.input_stream=self.input_factory(samplerate=16000,channels=1,dtype='int16',blocksize=1600,
                    device=self.config['input_device'],callback=self._capture)
                self.input_stream.start()
            self.report('communication_open',config=deepcopy(self.config))
            return self
        except BaseException:self.close();raise
    def _thread(self,target,name):
        t=threading.Thread(target=target,name=name);self.threads.append(t);t.start()
    def deliver(self,text,*,owner=None,response_id=None):
        """Generated conversational text only. Retention remains the caller's job."""
        if self.closed.is_set():raise RuntimeError('Communication closed')
        if not isinstance(text,str):raise ValueError('Reply must be text')
        rid=response_id or uuid.uuid4().hex
        self.report('generated',response_id=rid,owner=owner,text_sha256=hashlib.sha256(text.encode()).hexdigest(),characters=len(text))
        if self.config['text_output']:
            self.emit(text);self.report('displayed',response_id=rid,owner=owner)
        if self.config['voice_output']:
            try:self.outputs.put_nowait((rid,owner,text))
            except queue.Full:self.report('playback_unavailable',response_id=rid,reason='bounded_output_queue_full')
        return rid
    def speech_activity(self,active):
        active=bool(active)
        if active==self.speaking:return
        self.speaking=active;self.report('user_speech',active=active)
        if active and self.config['automatic_interruption']:self.interrupt()
    def interrupt(self):
        """Stops sound only; never cancels native memory or changes a reply."""
        with self._lock:
            if self.active_cancel is not None:self.active_cancel.set()
        # The audio callback sets only local state. Provider I/O is cancelled by
        # its consumer/close path, never by a real-time microphone callback.
        while True:
            try:rid,owner,_=self.outputs.get_nowait();self.report('playback_cancelled_before_start',response_id=rid,owner=owner);self.outputs.task_done()
            except queue.Empty:break
        self.report('audio_interruption_requested')
    def _capture(self,data,frames,timing,status):
        if self.closed.is_set():return
        self.statistics['capture_blocks']+=1
        if self.playing.is_set():self.statistics['concurrent_capture_blocks']+=1
        if status:self.report('audio_input_status',status=str(status))
        samples=array('h',bytes(data));rms=math.sqrt(sum(x*x for x in samples)/max(1,len(samples)))/32768
        now=time.monotonic()
        # Same existing demo RMS and trailing-silence constants. No semantic decision.
        if rms>.02:self._silence=None;self.speech_activity(True)
        elif self.speaking:
            if self._silence is None:self._silence=now
            elif now-self._silence>1.5:self.speech_activity(False)
        if self.playing.is_set() and not self.config['listen_while_speaking']:
            self._frames=[];self._start=None;return
        if self._start is None and rms>.02:self._start=now
        if self._start is not None:
            self._frames.append(bytes(data))
            if not self.speaking or now-self._start>=30:
                pcm=b''.join(self._frames);self._frames=[];self._start=None
                if len(pcm)>=16000:  # existing 0.5 s minimum accumulated duration
                    try:self.audio.put_nowait(pcm);self.statistics['utterances']+=1
                    except queue.Full:
                        self.statistics['overruns']+=1;self.report('input_overrun',reason='untranscribed_audio_queue_full')
    def _recognize_loop(self):
        while not self.closed.is_set():
            try:pcm=self.audio.get(timeout=.1)
            except queue.Empty:continue
            try:
                text=self.recognizer.transcribe(pcm,16000,self.closed)
                if text and text.strip() and not self.closed.is_set():
                    while not self.closed.is_set():
                        try:self.transcripts.put(text,timeout=.1);break
                        except queue.Full:continue
                    self.statistics['recognized']+=1;self.report('transcript_final',characters=len(text),text_sha256=hashlib.sha256(text.encode()).hexdigest())
            except Exception as exc:self.report('recognition_error',error=type(exc).__name__)
            finally:self.audio.task_done()
    def next_transcript(self,timeout=.2):
        try:return self.transcripts.get(timeout=timeout)
        except queue.Empty:return None
    def _play_loop(self):
        while not self.closed.is_set():
            try:rid,owner,text=self.outputs.get(timeout=.1)
            except queue.Empty:continue
            cancel=threading.Event();stream=None;rate=None;played=0;gain_last=None
            with self._lock:self.active_cancel=cancel
            self.playing.set();self.report('synthesis_start',response_id=rid,owner=owner)
            try:
                for chunk in self.synthesizer.synthesize(text,cancel):
                    if self.closed.is_set() or cancel.is_set():break
                    if rate is None:
                        rate=chunk.sample_rate
                        factory=self.output_factory
                        if factory is None:
                            import sounddevice as sd
                            factory=sd.RawOutputStream
                        stream=factory(samplerate=rate,channels=1,dtype='int16',device=self.config['output_device'])
                        self.output_stream=stream;stream.start()
                        self.report('playback_started',response_id=rid,owner=owner,sample_rate=rate)
                    if chunk.sample_rate!=rate or len(chunk.pcm)%2:raise ValueError('Speech stream changed format')
                    # Short device writes let live gain and stop apply within a chunk.
                    block=max(2,int(rate*.02)*2)
                    for offset in range(0,len(chunk.pcm),block):
                        if self.closed.is_set() or cancel.is_set():break
                        gain=self.config['voice_volume']*(self.config['ducking_level'] if self.speaking and self.config['duck_while_user_speaks'] else 1.)
                        if gain!=gain_last:self.report('playback_gain',response_id=rid,gain=gain);gain_last=gain
                        values=array('h',chunk.pcm[offset:offset+block]);out=array('h',(int(x*gain) for x in values)).tobytes()
                        underflow=stream.write(out);played+=len(values);self.statistics['played_frames']+=len(values)
                        if underflow:self.report('audio_output_underflow',response_id=rid)
                if played==0 and not cancel.is_set() and not self.closed.is_set():raise ValueError('Speech provider returned no playable audio')
                if stream is not None:
                    if cancel.is_set() or self.closed.is_set():stream.abort()
                    else:stream.stop()
                self.report('playback_finished',response_id=rid,owner=owner,submitted_frames=played,sample_rate=rate,interrupted=cancel.is_set() or self.closed.is_set(),heard_status='unknown')
            except Exception as exc:self.report('playback_error',response_id=rid,error=type(exc).__name__,submitted_frames=played)
            finally:
                if stream is not None:stream.close()
                self.output_stream=None;self.playing.clear()
                with self._lock:self.active_cancel=None
                self.outputs.task_done()
    def wait_playback(self,timeout=120):
        end=time.monotonic()+timeout
        while self.outputs.unfinished_tasks and time.monotonic()<end and not self.closed.is_set():time.sleep(.02)
        return not self.outputs.unfinished_tasks
    def close(self):
        if self.closed.is_set():return
        self.closed.set();self.interrupt()
        if self.input_stream is not None:self.input_stream.stop();self.input_stream.close();self.input_stream=None
        for provider in (self.recognizer,self.synthesizer):
            if provider is not None:provider.cancel()
        for t in self.threads:t.join(timeout=65)
        for provider in (self.recognizer,self.synthesizer):
            if provider is not None:provider.close()
        remaining=[t.name for t in self.threads if t.is_alive()]
        self.report('communication_closed',statistics=dict(self.statistics),remaining_workers=remaining)
        if remaining:raise RuntimeError('Speech workers did not release: '+','.join(remaining))
    def __enter__(self):return self.start()
    def __exit__(self,*args):self.close()
