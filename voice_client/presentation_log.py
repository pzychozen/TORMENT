"""Small presentation receipts, not a copy of conversational or thought memory."""
import json,os,threading,uuid,sys
from pathlib import Path
from datetime import datetime,timezone

class PresentationLog:
    def __init__(self,directory):
        path=Path(directory);path.mkdir(parents=True,exist_ok=True)
        self.path=path/('presentation-'+uuid.uuid4().hex+'.jsonl')
        self.stream=self.path.open('x',encoding='utf-8');self.lock=threading.Lock();self.failed=False
    def __call__(self,event):
        with self.lock:
            if self.failed:return
            try:
                self.stream.write(json.dumps(dict(utc=datetime.now(timezone.utc).isoformat(),**event),ensure_ascii=False)+'\n')
                self.stream.flush()
            except OSError:
                self.failed=True
                print('Presentation receipt storage unavailable; native memory remains independent.',file=sys.stderr,flush=True)
    def close(self):
        with self.lock:
            if not self.stream.closed:self.stream.flush();os.fsync(self.stream.fileno());self.stream.close()
    def __enter__(self):return self
    def __exit__(self,*args):self.close()
