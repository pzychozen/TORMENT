"""Optional isolated model owner; termination releases its complete allocation."""
import json,sys
from contextlib import redirect_stdout

model=None
for line in sys.stdin:
    try:
        request=json.loads(line)
        with redirect_stdout(sys.stderr):
            import whisper,numpy as np
            if model is None:model=whisper.load_model(request['model'])
            pcm=np.fromfile(request['path'],dtype='<i2').astype(np.float32)/32768
            result=model.transcribe(pcm,language=request['language'] or None)
        output=dict(text=result.get('text',''))
    except Exception as error:output=dict(error=type(error).__name__)
    print(json.dumps(output,ensure_ascii=False),flush=True)
