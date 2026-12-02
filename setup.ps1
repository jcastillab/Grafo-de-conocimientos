<#
.SYNOPSIS
  Deja el grafo/RAG listo en este equipo (idempotente; se puede repetir).
.DESCRIPTION
  1. Comprueba Python >= 3.9.
  2. Indexa la carpeta base (por defecto, la carpeta que contiene este repositorio).
  3. Opcional: registra el plugin de Claude Code, añade `grafo` al PATH del usuario,
     programa la actualización periódica.
  Nada de lo opcional se hace sin su interruptor.
.EXAMPLE
  .\setup.ps1 -Base "D:\proyectos\IDEA" -Plugin -Path -Programar
#>
param(
    [string]$Base,
    [switch]$Plugin,     # registra el plugin "equipo" en Claude Code (requiere el CLI `claude`)
    [switch]$Path,       # añade este repositorio al PATH del usuario para usar `grafo ...` en cualquier sitio
    [switch]$Programar,  # crea una tarea programada horaria (schtasks) que ejecuta `grafo actualizar`
    [switch]$Embeddings, # búsqueda semántica: crea .grafo/venv, instala fastembed y descarga el modelo (~0,6 GB; el primer cálculo tarda ~15-20 min en CPU)
    [switch]$SinIndice   # no ejecuta la primera indexación
)
$ErrorActionPreference = 'Stop'
$aqui = Split-Path -Parent $MyInvocation.MyCommand.Path

$py = $null
foreach ($c in @('python', 'py')) {
    $cmd = Get-Command $c -ErrorAction SilentlyContinue
    if ($cmd) { $py = $cmd.Source; break }
}
if (-not $py) { throw 'No se encontró Python. Instala Python 3.9+ (https://www.python.org) y repite.' }
$version = & $py -c "import sys; print('%d.%d' % sys.version_info[:2])"
if ([version]$version -lt [version]'3.9') { throw "Se requiere Python 3.9+, hay $version." }
& $py -c "import sqlite3; c=sqlite3.connect(':memory:'); c.execute('create virtual table t using fts5(a)')" 2>$null
if ($LASTEXITCODE -ne 0) { throw 'Este Python no tiene SQLite FTS5; usa la distribución oficial de python.org.' }
Write-Host "Python $version OK ($py)"

# Recuerda dónde está el repositorio (lo usa el hook del plugin cuando se instala por copia).
Set-Content -Path (Join-Path $HOME '.grafo-home') -Value $aqui -Encoding UTF8

if ($Embeddings) {
    & $py (Join-Path $aqui 'tools\grafo.py') embeddings instalar
    if ($LASTEXITCODE -ne 0) { throw 'La instalación de embeddings falló.' }
}

if (-not $SinIndice) {
    $args = @('actualizar')
    if ($Base) { $args += @('--base', $Base) }
    & $py (Join-Path $aqui 'tools\grafo.py') @args
    if ($LASTEXITCODE -ne 0) { throw 'La indexación falló.' }
}

if ($Plugin) {
    if (-not (Get-Command claude -ErrorAction SilentlyContinue)) {
        Write-Warning 'No se encontró el CLI `claude`; instala el plugin a mano (equipo-agentes\README.md).'
    } else {
        claude plugin marketplace add (Join-Path $aqui 'equipo-agentes')
        claude plugin install equipo@equipo-agentes
        Write-Host 'Plugin instalado. Reinicia Claude Code.'
    }
}

if ($Path) {
    $actual = [Environment]::GetEnvironmentVariable('Path', 'User')
    if (($actual -split ';') -notcontains $aqui) {
        [Environment]::SetEnvironmentVariable('Path', ($actual.TrimEnd(';') + ';' + $aqui), 'User')
        Write-Host "Añadido al PATH de usuario: $aqui (abre una terminal nueva)."
    }
}

if ($Programar) {
    $accion = "`"$py`" `"$(Join-Path $aqui 'tools\grafo.py')`" actualizar --silencioso"
    schtasks /Create /F /SC HOURLY /TN 'GrafoActualizar' /TR $accion | Out-Null
    Write-Host 'Tarea programada GrafoActualizar creada (cada hora). Quitar: schtasks /Delete /TN GrafoActualizar /F'
}
Write-Host "`nListo. Prueba:  .\grafo.cmd buscar `"tu consulta`"   |   .\grafo.cmd verificar"
