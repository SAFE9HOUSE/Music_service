# Генератор seed WAV на PowerShell
$seeds = @(
    @{Id=1; File="neon.wav"; Freq=440; Dur=30},
    @{Id=2; File="afterglow.wav"; Freq=330; Dur=25},
    @{Id=3; File="midnight.wav"; Freq=550; Dur=35},
    @{Id=4; File="glass.wav"; Freq=220; Dur=40},
    @{Id=5; File="orbit.wav"; Freq=660; Dur=28}
)

$outDir = "seed"
New-Item -ItemType Directory -Force -Path $outDir | Out-Null

foreach ($s in $seeds) {
    $path = Join-Path $outDir $s.File
    $sampleRate = 44100
    $numSamples = [int]($sampleRate * $s.Dur)
    $dataSize = $numSamples * 2

    $fs = [System.IO.File]::Create($path)
    $bw = New-Object System.IO.BinaryWriter($fs)

    # WAV заголовок
    $bw.Write([char[]]"RIFF")
    $bw.Write([int](36 + $dataSize))
    $bw.Write([char[]]"WAVE")
    $bw.Write([char[]]"fmt ")
    $bw.Write([int]16)
    $bw.Write([int16]1)
    $bw.Write([int16]1)
    $bw.Write([int]$sampleRate)
    $bw.Write([int]($sampleRate * 2))
    $bw.Write([int16]2)
    $bw.Write([int16]16)
    $bw.Write([char[]]"data")
    $bw.Write([int]$dataSize)

    # Синусоида
    $amp = 0.3 * 32767
    for ($i = 0; $i -lt $numSamples; $i++) {
        $t = $i / $sampleRate
        $env = 1.0
        if ($t -lt 0.5) { $env = $t / 0.5 }
        elseif ($t -gt $s.Dur - 0.5) { $env = ($s.Dur - $t) / 0.5 }
        $val = [int]($amp * $env * [math]::Sin(2 * [math]::PI * $s.Freq * $t))
        $bw.Write([int16]$val)
    }

    $bw.Close()
    $fs.Close()
    Write-Host "[$($s.Id)] $($s.File) ($($s.Freq) Hz, $($s.Dur)s) -> $path"
}

Write-Host "Done."