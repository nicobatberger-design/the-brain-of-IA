<#
.SYNOPSIS
    vault-doctor : santé du vault (frontmatter, wikilinks cassés, notes
    orphelines, notes à relire, dossiers vides).

.DESCRIPTION
    Version générique du kit the-brain-of-ia. Lecture seule : ce script ne
    modifie rien, il rapporte. Le contenu de CERVEAU/cerveau-prive/ n'est
    jamais lu (seule son existence est vérifiée).

    Contrôles :
      1. Frontmatter manquant dans les dossiers de notes.
      2. Wikilinks [[...]] vers des notes inexistantes (résolution proche
         d'Obsidian : nom seul = basename, chemin = suffixe de chemin).
         Comme Obsidian, un [[...]] écrit dans du code (`...` ou bloc ```)
         n'est pas un lien. Les gabarits de templates/ sont laissés de côté :
         leurs [[…]] sont des emplacements à remplir, pas des liens (une
         note créée depuis un gabarit, elle, est contrôlée). Le dossier de
         réglages .obsidian/ n'est jamais parcouru.
      3. Notes orphelines dans permanent/ (aucun wikilink entrant depuis
         une autre note) — informatif : une note orpheline n'est pas une
         faute, mais un graphe utile relie ses notes.
      4. Notes dont le review_after est dépassé.
      5. Dossiers attendus vides ou absents.
      6. Optionnel : taille d'un fichier mémoire hérité (-LegacyMemoryPath)
         et dérive entre un dossier mémoire hérité et permanent/
         (-LegacyMemoryDir). Aucun chemin personnel par défaut.

.PARAMETER VaultPath
    Racine du vault. Par défaut : $env:CERVEAU_VAULT, sinon le dossier
    « vault » voisin du dossier scripts/ du kit, sinon le dossier parent
    de ce script.

.PARAMETER LegacyMemoryPath
    Fichier mémoire hérité à surveiller (ex. un MEMORY.md chargé à chaque
    session). Absent = contrôle sauté.

.PARAMETER LegacyMemoryDir
    Dossier mémoire hérité à comparer à permanent/. Absent = contrôle sauté.

.PARAMETER Json
    Sortie JSON (infos/warnings/errors + code) au lieu du rapport texte.

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File .\vault-doctor.ps1 -VaultPath <chemin-du-vault>

.NOTES
    Code de retour : 0 = propre, 1 = avertissements, 2 = erreurs.
    Éprouvé sous Windows (PowerShell 5.1), en texte et en -Json.
#>
[CmdletBinding()]
param(
    [string]$VaultPath = $env:CERVEAU_VAULT,
    [string]$LegacyMemoryPath,
    [string]$LegacyMemoryDir,
    [switch]$Json
)

$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$ErrorActionPreference = 'Stop'

if (-not $VaultPath) {
    $kitVault = Join-Path (Split-Path $PSScriptRoot -Parent) 'vault'
    if (Test-Path (Join-Path $kitVault 'CERVEAU.md')) { $VaultPath = $kitVault }
    else { $VaultPath = Split-Path $PSScriptRoot -Parent }
}
if (-not (Test-Path $VaultPath)) {
    Write-Host "ERREUR : vault introuvable : $VaultPath" -ForegroundColor Red
    exit 2
}

$warnings = @(); $errors = @(); $infos = @()
$scanDirs = @('permanent', 'projects', 'logs', 'inbox', 'templates')
$exclusions = '*\cerveau-prive\*', '*\_archive\*', '*\node_modules\*', '*\.git\*', '*\.obsidian\*'

function Test-Exclu([string]$chemin) {
    foreach ($motif in $exclusions) { if ($chemin -like $motif) { return $true } }
    return $false
}
function Get-Relatif([string]$chemin) {
    return $chemin.Replace("$VaultPath\", '').Replace('\', '/')
}

if (-not $Json) {
    Write-Host "=== vault-doctor — $(Get-Date -Format 'yyyy-MM-dd HH:mm') ==="
    Write-Host "Vault : $VaultPath"
    Write-Host ''
}

# Inventaire des notes (hors cerveau privé et dossiers techniques).
$toutesNotes = @(Get-ChildItem -Path $VaultPath -Filter '*.md' -Recurse -File -ErrorAction SilentlyContinue |
                 Where-Object { -not (Test-Exclu $_.FullName) })
$basenames = @{}
$relPaths = New-Object System.Collections.Generic.List[string]
foreach ($note in $toutesNotes) {
    $basenames[$note.BaseName] = $true
    $relPaths.Add(((Get-Relatif $note.FullName) -replace '\.md$', ''))
}

# 1. Frontmatter manquant -------------------------------------------------------
if (-not $Json) { Write-Host '[1/6] Frontmatter...' }
$missingFrontmatter = @()
foreach ($dir in $scanDirs) {
    $path = Join-Path $VaultPath $dir
    if (-not (Test-Path $path)) { continue }
    Get-ChildItem -Path $path -Filter '*.md' -Recurse -File -ErrorAction SilentlyContinue |
        Where-Object { -not (Test-Exclu $_.FullName) } |
        ForEach-Object {
            if ($_.Name -in @('CLAUDE.md', 'README.md')) { return }
            $firstLine = Get-Content $_.FullName -TotalCount 1 -Encoding UTF8 -ErrorAction SilentlyContinue
            if ($firstLine -ne '---') { $missingFrontmatter += Get-Relatif $_.FullName }
        }
}
if ($missingFrontmatter.Count -gt 0) {
    $warnings += "Frontmatter manquant ($($missingFrontmatter.Count)) : $($missingFrontmatter -join ', ')"
} else { $infos += 'Frontmatter : OK' }

# 2. Wikilinks cassés + liens entrants (pour les orphelines) -------------------
if (-not $Json) { Write-Host '[2/6] Wikilinks cassés...' }
$brokenLinks = @()
$liensEntrants = @{}
foreach ($note in $toutesNotes) {
    # Gabarits : leurs [[…]] sont des emplacements à remplir, pas des liens.
    if ((Get-Relatif $note.FullName) -like 'templates/*') { continue }
    $content = Get-Content $note.FullName -Raw -Encoding UTF8 -ErrorAction SilentlyContinue
    if (-not $content) { continue }
    # Comme Obsidian : un [[...]] dans du code (bloc ``` ou `...`) n'est pas un lien.
    $content = [regex]::Replace($content, '(?s)```.*?```', '')
    $content = [regex]::Replace($content, '`[^`\r\n]*`', '')
    foreach ($m in [regex]::Matches($content, '\[\[([^\]\|#]+?)(?:\|[^\]]+)?\]\]')) {
        $target = $m.Groups[1].Value.Trim() -replace '\\', '/'
        if ($target -like '*..*') { continue }
        $nomCible = (Split-Path $target -Leaf)
        if ($nomCible -ne $note.BaseName) { $liensEntrants[$nomCible] = $true }
        $found = $false
        if ($target -match '/') {
            foreach ($p in $relPaths) {
                if ($p -eq $target -or $p.EndsWith("/$target")) { $found = $true; break }
            }
        } else {
            $found = $basenames.ContainsKey($target)
        }
        if (-not $found) { $brokenLinks += ((Get-Relatif $note.FullName) + ' -> [[' + $target + ']]') }
    }
}
if ($brokenLinks.Count -gt 0) {
    $first5 = ($brokenLinks | Select-Object -First 5) -join '; '
    $warnings += "Wikilinks cassés : $($brokenLinks.Count) (premiers : $first5)"
} else { $infos += 'Wikilinks : OK' }

# 3. Notes orphelines dans permanent/ -------------------------------------------
if (-not $Json) { Write-Host '[3/6] Notes orphelines...' }
$orphelines = @()
$permDir = Join-Path $VaultPath 'permanent'
if (Test-Path $permDir) {
    Get-ChildItem -Path $permDir -Filter '*.md' -Recurse -File -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -ne 'README.md' } |
        ForEach-Object { if (-not $liensEntrants.ContainsKey($_.BaseName)) { $orphelines += $_.BaseName } }
}
if ($orphelines.Count -gt 0) {
    $infos += "Notes permanent/ sans lien entrant ($($orphelines.Count)) : $($orphelines -join ', ')"
} else { $infos += 'Notes orphelines : aucune' }

# 4. Notes à relire (review_after dépassé) --------------------------------------
if (-not $Json) { Write-Host '[4/6] review_after dépassés...' }
$today = Get-Date
$toReview = @()
foreach ($note in $toutesNotes) {
    $lines = Get-Content $note.FullName -TotalCount 20 -Encoding UTF8 -ErrorAction SilentlyContinue
    foreach ($ln in $lines) {
        if ($ln -match '^review_after:\s+(\d{4}-\d{2}-\d{2})') {
            try {
                $reviewDate = [datetime]::ParseExact($Matches[1], 'yyyy-MM-dd', $null)
                if ($reviewDate -lt $today) { $toReview += "$(Get-Relatif $note.FullName) (review_after: $($Matches[1]))" }
            } catch { }
        }
    }
}
if ($toReview.Count -gt 0) {
    $warnings += "Notes à relire ($($toReview.Count)) : $($toReview -join ', ')"
} else { $infos += 'review_after : OK' }

# 5. Dossiers attendus ------------------------------------------------------------
if (-not $Json) { Write-Host '[5/6] Dossiers attendus...' }
foreach ($dir in @('permanent', 'projects', 'logs', 'inbox', 'templates', 'CERVEAU')) {
    $path = Join-Path $VaultPath $dir
    if (-not (Test-Path $path)) {
        $warnings += "Dossier absent : $dir/"
    } elseif ((Get-ChildItem $path -Recurse -File -ErrorAction SilentlyContinue | Measure-Object).Count -eq 0) {
        $infos += "Dossier vide : $dir/"
    }
}
# Existence du cerveau privé seulement : son contenu n'est jamais lu ici.
if (-not (Test-Path (Join-Path $VaultPath 'CERVEAU\cerveau-prive'))) {
    $infos += 'CERVEAU/cerveau-prive/ absent (à créer si tu veux un magasin jamais indexé)'
}

# 6. Mémoire héritée (optionnel, chemins fournis par l'utilisateur) -------------
if (-not $Json) { Write-Host '[6/6] Mémoire héritée (si configurée)...' }
if ($LegacyMemoryPath) {
    if (Test-Path $LegacyMemoryPath) {
        $lines = (Get-Content $LegacyMemoryPath -Encoding UTF8).Count
        if ($lines -gt 180) { $errors += "Mémoire héritée = $lines lignes (> 180, risque de troncature)" }
        elseif ($lines -gt 120) { $warnings += "Mémoire héritée = $lines lignes (> 120, à surveiller)" }
        else { $infos += "Mémoire héritée = $lines lignes (OK)" }
    } else {
        $warnings += "Mémoire héritée introuvable : $LegacyMemoryPath"
    }
}
if ($LegacyMemoryDir -and (Test-Path $LegacyMemoryDir) -and (Test-Path $permDir)) {
    $legacyFiles = @(Get-ChildItem $LegacyMemoryDir -Filter '*.md' -File |
                     Where-Object { $_.Name -ne 'MEMORY.md' } | ForEach-Object { $_.Name })
    $vaultFiles = @(Get-ChildItem $permDir -Filter '*.md' -File | ForEach-Object { $_.Name })
    $onlyInVault = @($vaultFiles | Where-Object { $_ -notin $legacyFiles })
    $onlyInLegacy = @($legacyFiles | Where-Object { $_ -notin $vaultFiles })
    if ($onlyInVault.Count -gt 5 -or $onlyInLegacy.Count -gt 0) {
        $warnings += "Dérive mémoire : $($onlyInVault.Count) fichier(s) seulement dans le vault, $($onlyInLegacy.Count) seulement dans l'hérité"
    } else {
        $infos += "Dérive mémoire : $($onlyInVault.Count) vault seul, $($onlyInLegacy.Count) hérité seul (acceptable)"
    }
}

# Rapport -------------------------------------------------------------------------
$exitCode = 0
if ($errors.Count -gt 0) { $exitCode = 2 } elseif ($warnings.Count -gt 0) { $exitCode = 1 }

if ($Json) {
    @{ vault = $VaultPath; infos = @($infos); warnings = @($warnings); errors = @($errors); exitCode = $exitCode } |
        ConvertTo-Json -Depth 4
} else {
    Write-Host ''
    Write-Host '=== RAPPORT ==='
    foreach ($i in $infos)    { Write-Host "[OK]    $i" -ForegroundColor Green }
    foreach ($w in $warnings) { Write-Host "[WARN]  $w" -ForegroundColor Yellow }
    foreach ($e in $errors)   { Write-Host "[ERROR] $e" -ForegroundColor Red }
    Write-Host ''
    if ($exitCode -eq 2) { Write-Host "Verdict : ERREURS ($($errors.Count))" -ForegroundColor Red }
    elseif ($exitCode -eq 1) { Write-Host "Verdict : AVERTISSEMENTS ($($warnings.Count))" -ForegroundColor Yellow }
    else { Write-Host 'Verdict : PROPRE' -ForegroundColor Green }
}
exit $exitCode
