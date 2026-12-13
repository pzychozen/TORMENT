"""Replaceable speech providers. PCM output is signed 16-bit little-endian mono.

No implicit provider fallback and no language generation, memory or identity.
"""
from dataclasses import dataclass
import asyncio,io,json,os,queue,subprocess,tempfile,threading,time,wave,sys
from pathlib import Path


@dataclass(frozen=True)
class AudioChunk:
    pcm: bytes
    sample_rate: int


def wav_bytes(pcm,rate=16000):
    stream=io.BytesIO()
    with wave.open(stream,'wb') as w:w.setnchannels(1);w.setsampwidth(2);w.setframerate(rate);w.writeframes(pcm)
    return stream.getvalue()


class WindowsSpeech:
    def __init__(self,spec):self.spec=spec;self.process=None;self.closed=False;self.lock=threading.Lock()
    def _run(self,request,cancel):
        if self.closed:raise RuntimeError('Speech provider closed')
        with tempfile.TemporaryDirectory(prefix='torment-speech-') as directory:
            if request['action']=='synthesize':request=dict(request,output=str(Path(directory)/'stream.pcm'))
            p=Path(directory)/'request.json';p.write_text(json.dumps(request,ensure_ascii=False),encoding='utf-8')
            # Process-local execution policy only; no machine policy is modified.
            with self.lock:
                self.process=subprocess.Popen(['powershell.exe','-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',str(Path(__file__).with_name('windows_speech.ps1')),'-RequestFile',str(p)],stdout=subprocess.PIPE,stderr=subprocess.PIPE,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                process=self.process
            try:
                if request['action']=='synthesize':
                    output=Path(request['output'])
                    while not output.exists() and process.poll() is None and not cancel.is_set():time.sleep(.01)
                    if output.exists():
                        with output.open('rb') as stream:
                            while not cancel.is_set():
                                data=stream.read(1280)
                                if data:yield data
                                elif process.poll() is not None:break
                                else:time.sleep(.01)
                else:
                    while not cancel.is_set():
                        data=process.stdout.read(1280)
                        if not data:break
                        yield data
                if cancel.is_set() and process.poll() is None:process.terminate()
                process.wait(timeout=10)
                if process.returncode and not cancel.is_set():raise RuntimeError('Windows speech failed; verify the selected installed model/voice')
            finally:
                if process.poll() is None:process.kill();process.wait(timeout=10)
                process.stdout.close();process.stderr.close()
                with self.lock:
                    if self.process is process:self.process=None
    def synthesize(self,text,cancel):
        if not self.spec.get('voice'):raise ValueError('Select an installed Windows voice explicitly')
        for data in self._run(dict(action='synthesize',voice=self.spec['voice'],text=text),cancel):yield AudioChunk(data,16000)
    def transcribe(self,pcm,rate,cancel):
        if not self.spec.get('model'):raise ValueError('Select an installed Windows recognizer explicitly')
        with tempfile.TemporaryDirectory(prefix='torment-asr-') as d:
            p=Path(d)/'utterance.wav';p.write_bytes(wav_bytes(pcm,rate))
            raw=b''.join(self._run(dict(action='recognize',model=self.spec['model'],audio=str(p)),cancel))
        return '' if cancel.is_set() else json.loads(raw.decode('utf-8-sig'))['text']
    def cancel(self):
        with self.lock:
            if self.process is not None and self.process.poll() is None:self.process.terminate()
    def close(self):self.closed=True;self.cancel()


class HttpSpeech:
    def __init__(self,spec,*,voicebox=False):
        import requests
        if not spec.get('endpoint') or not spec.get('model'):raise ValueError('Select speech endpoint and model explicitly')
        self.spec=spec;self.voicebox=voicebox;self.response=None
        key=spec.get('credential_env')
        if key:
            token=os.environ.get(key)
            if not token:raise ValueError('Selected speech credential environment variable is unset')
        self.session=requests.Session()
        if key:self.session.headers['Authorization']='Bearer '+token
    def transcribe(self,pcm,rate,cancel):
        with self.session.post(self.spec['endpoint'].rstrip('/')+'/audio/transcriptions',data=dict(model=self.spec['model'],language=self.spec['language']),files={'file':('utterance.wav',wav_bytes(pcm,rate),'audio/wav')},timeout=(10,60)) as r:
            self.response=r;r.raise_for_status();value=r.json()
        self.response=None
        text=value.get('text')
        if not isinstance(text,str):raise ValueError('Speech service returned no transcript')
        return '' if cancel.is_set() else text
    def synthesize(self,text,cancel):
        if not self.spec.get('voice'):raise ValueError('Select a speech voice explicitly')
        if self.voicebox:
            payload=dict(text=text,engine=self.spec['model'],profile_id=self.spec['voice'],language='en',normalize=False,crossfade_ms=0)
            route='/generate/stream'
        else:
            payload=dict(input=text,model=self.spec['model'],voice=self.spec['voice'],response_format='pcm');route='/audio/speech'
        with self.session.post(self.spec['endpoint'].rstrip('/')+route,json=payload,stream=True,timeout=(10,60)) as r:
            self.response=r;r.raise_for_status()
            if self.voicebox:
                # Decode the incoming container progressively, not r.content.
                import av
                with av.open(r.raw,mode='r') as container:
                    resampler=av.AudioResampler(format='s16',layout='mono',rate=24000)
                    for frame in container.decode(audio=0):
                        if cancel.is_set():break
                        for f in resampler.resample(frame):yield AudioChunk(f.to_ndarray().tobytes(),24000)
            else:
                tail=b''
                for data in r.iter_content(1920):
                    if cancel.is_set():break
                    data=tail+data;n=len(data)//2*2;tail=data[n:]
                    if n:yield AudioChunk(data[:n],24000)
                if tail and not cancel.is_set():raise ValueError('Incomplete PCM sample from speech service')
        self.response=None
    def cancel(self):
        if self.response is not None:self.response.close()
    def close(self):self.cancel();self.session.close()


class WhisperRecognition:
    def __init__(self,spec):
        if not spec['model']:raise ValueError('Select Whisper model explicitly')
        self.spec=spec;self.process=None;self.closed=False;self.lock=threading.Lock()
    def transcribe(self,pcm,rate,cancel):
        if rate!=16000:raise ValueError('Whisper input requires 16 kHz mono')
        if self.closed:raise RuntimeError('Recognizer closed')
        with self.lock:
            if self.process is None:
                self.process=subprocess.Popen([sys.executable,str(Path(__file__).with_name('whisper_worker.py'))],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,encoding='utf-8',creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            p=self.process
        with tempfile.TemporaryDirectory(prefix='torment-whisper-') as d:
            audio=Path(d)/'input.pcm';audio.write_bytes(pcm)
            p.stdin.write(json.dumps(dict(path=str(audio),model=self.spec['model'],language=self.spec['language']))+'\n');p.stdin.flush()
            line=p.stdout.readline()
        if cancel.is_set():return ''
        if not line:raise RuntimeError('Whisper worker stopped; check selected model and optional installation')
        result=json.loads(line)
        if 'error' in result:raise RuntimeError('Whisper recognition failed: '+result['error'])
        return result['text']
    def cancel(self):
        with self.lock:
            p=self.process
            if p is not None and p.poll() is None:p.terminate()
    def close(self):
        self.closed=True;self.cancel()
        with self.lock:
            p=self.process
            if p is not None:
                p.wait(timeout=10);p.stdin.close();p.stdout.close();self.process=None


class EdgeSynthesis:
    """Explicit external provider. Decoder consumes incoming MP3 incrementally."""
    def __init__(self,spec):self.spec=spec;self.loop=None;self.task=None;self.closed=False;self.stop=threading.Event()
    def synthesize(self,text,cancel):
        import av,edge_tts
        if self.closed:raise RuntimeError('Speech provider closed')
        self.stop.clear()
        stopped=lambda:cancel.is_set() or self.stop.is_set()
        if not self.spec['voice']:raise ValueError('Select Edge voice explicitly')
        q=queue.Queue(maxsize=16);failure=[]
        class Stream:
            def __init__(self):self.tail=b'';self.done=False
            def read(self,n):
                if n<0:n=4096
                while not self.tail and not self.done and not stopped():
                    try:v=q.get(timeout=.1)
                    except queue.Empty:continue
                    if v is None:self.done=True
                    else:self.tail=v
                out,self.tail=self.tail[:n],self.tail[n:];return out
        async def receive():
            try:
                async for item in edge_tts.Communicate(text,self.spec['voice']).stream():
                    if stopped():break
                    if item['type']=='audio':
                        while not stopped():
                            try:q.put_nowait(item['data']);break
                            except queue.Full:await asyncio.sleep(.02)
            except asyncio.CancelledError:pass
            except Exception as e:failure.append(type(e).__name__)
            finally:
                while not stopped():
                    try:q.put_nowait(None);break
                    except queue.Full:await asyncio.sleep(.02)
        def worker():
            self.loop=asyncio.new_event_loop();self.task=self.loop.create_task(receive())
            try:self.loop.run_until_complete(self.task)
            finally:self.loop.close();self.loop=None;self.task=None
        thread=threading.Thread(target=worker,name='speech-edge');thread.start()
        try:
            with av.open(Stream(),format='mp3',mode='r') as c:
                resample=av.AudioResampler(format='s16',layout='mono',rate=24000)
                for frame in c.decode(audio=0):
                    if cancel.is_set():break
                    for f in resample.resample(frame):yield AudioChunk(f.to_ndarray().tobytes(),24000)
            if failure and not cancel.is_set():raise RuntimeError('Selected external synthesis failed')
        except Exception as error:
            if failure:raise RuntimeError('External speech transport failed: '+failure[0]) from error
            raise
        finally:
            self.stop.set()
            if thread.is_alive():self.cancel()
            thread.join(timeout=10)
            if thread.is_alive():raise RuntimeError('Speech worker did not stop')
    def cancel(self):
        self.stop.set()
        loop,task=self.loop,self.task
        if loop is not None and task is not None and not loop.is_closed():loop.call_soon_threadsafe(task.cancel)
    def close(self):self.closed=True;self.cancel()


def recognition(spec):
    if spec['provider']=='windows':return WindowsSpeech(spec)
    if spec['provider']=='whisper':return WhisperRecognition(spec)
    if spec['provider']=='openai-compatible':return HttpSpeech(spec)
    raise ValueError('Select a recognition provider explicitly')


def synthesis(spec):
    if spec['provider']=='windows':return WindowsSpeech(spec)
    if spec['provider']=='edge':return EdgeSynthesis(spec)
    if spec['provider'] in ('voicebox','openai-compatible'):return HttpSpeech(spec,voicebox=spec['provider']=='voicebox')
    raise ValueError('Select a synthesis provider explicitly')
