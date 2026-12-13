param([Parameter(Mandatory=$true)][string]$RequestFile)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$request = Get-Content -LiteralPath $RequestFile -Raw -Encoding UTF8 | ConvertFrom-Json
if ($request.action -eq 'synthesize') {
    $speech = New-Object System.Speech.Synthesis.SpeechSynthesizer
    try {
        $speech.SelectVoice($request.voice)
        $format = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
        $output = New-Object System.IO.FileStream([string]$request.output, [IO.FileMode]::Create, [IO.FileAccess]::Write, [IO.FileShare]::ReadWrite, 1, [IO.FileOptions]::WriteThrough)
        $speech.SetOutputToAudioStream($output, $format)
        $speech.Speak([string]$request.text)
        $output.Flush()
    } finally { $speech.Dispose(); if ($null -ne $output) { $output.Dispose() } }
} elseif ($request.action -eq 'recognize') {
    $recognizer = New-Object System.Speech.Recognition.SpeechRecognitionEngine([string]$request.model)
    try {
        $grammar = New-Object System.Speech.Recognition.DictationGrammar
        $recognizer.LoadGrammar($grammar)
        $recognizer.SetInputToWaveFile([string]$request.audio)
        $parts = New-Object 'System.Collections.Generic.List[string]'
        $resultId = 'speech-result-' + [guid]::NewGuid().ToString()
        $completeId = 'speech-complete-' + [guid]::NewGuid().ToString()
        Register-ObjectEvent -InputObject $recognizer -EventName SpeechRecognized -SourceIdentifier $resultId | Out-Null
        Register-ObjectEvent -InputObject $recognizer -EventName RecognizeCompleted -SourceIdentifier $completeId | Out-Null
        try {
            $recognizer.RecognizeAsync([System.Speech.Recognition.RecognizeMode]::Multiple)
            $done = $false
            while (-not $done) {
                $event = Wait-Event -Timeout 1
                foreach ($item in @(Get-Event)) {
                    if ($item.SourceIdentifier -eq $resultId) { $parts.Add($item.SourceEventArgs.Result.Text); Remove-Event -EventIdentifier $item.EventIdentifier }
                    elseif ($item.SourceIdentifier -eq $completeId) {
                        if ($null -ne $item.SourceEventArgs.Error) { throw $item.SourceEventArgs.Error }
                        $done = $true; Remove-Event -EventIdentifier $item.EventIdentifier
                    }
                }
            }
        } finally {
            Unregister-Event -SourceIdentifier $resultId -ErrorAction SilentlyContinue
            Unregister-Event -SourceIdentifier $completeId -ErrorAction SilentlyContinue
        }
        $text = [string]::Join(' ', $parts)
        [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
        [Console]::WriteLine((@{text=$text} | ConvertTo-Json -Compress))
    } finally { $recognizer.Dispose() }
} else { throw 'Unsupported speech action' }
