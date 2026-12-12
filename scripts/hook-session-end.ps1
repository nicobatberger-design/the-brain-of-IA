<#
.SYNOPSIS
    Hook SessionEnd (Claude Code) : scan de secrets, journal automatique,
    et — seulement si tu l'as activé — commit (et push) du vault.

.DESCRIPTION
    Version générique du kit the-brain-of-ia. Si le vault contient des
    modifications non commitées :
      1. Scan de secrets intégré sur les fichiers modifiés (motifs de clés
         connus + fichiers sensibles type .env). Un secret critique bloque
         tout commit automatique. Ce scan est un filet, pas une garantie :
         il ne remplace ni la vigilance ni un outil dédié.
      2. Si CERVEAU/cerveau-prive/ fait partie des modifications, aucun
         commit automatique : le cerveau privé ne part jamais dans git
         par automatisme.
      3. À partir de 3 fichiers modifiés, un journal de session automatique
         est écrit (dans le projet dominant si la majorité des modifications
         y sont, sinon dans logs/) pour ne pas dépendre d'un geste manuel.
      4. Commit local UNIQUEMENT avec -AutoCommit. Push UNIQUEMENT avec
         -Push (qui exige -AutoCommit) : aucun acte sortant par défaut,
         conformément au principe du kit. install.ps1 expose ces choix
         en options explicites (-EnableAutoCommit, -EnablePush).
      5. Réindexation optionnelle : si -EngineCmd (ou $env:CERVEAU_ENGINE_CMD)
         désigne une commande, elle est lancée détachée, au plus une fois
         par tranche de 10 minutes, seulement si le vault a changé.

    Termine toujours sur exit 0 : un abort ou une erreur sont des cas gérés,
    pas des défaillances du hook. Le résultat est rendu en JSON
    { systemMessage } pour Claude Code.

    Attention : enregistré sur l'événement Stop, ce hook se déclencherait à
    chaque réponse. install.ps1 l'enregistre sur SessionEnd.

.PARAMETER VaultPath
    Racine du vault. Par défaut : $env:CERVEAU_VAULT, sinon le dossier
    « vault » voisin du dossier scripts/ du kit, sinon le dossier parent
    de ce script.

.PARAMETER AutoCommit
    Autorise le commit local automatique après scan de secrets.

.PARAMETER Push
    Autorise le push vers chaque remote configuré (3 tentatives par remote,
    pause croissante). Exige -AutoCommit.

.PARAMETER EngineCmd
    Commande de réindexation optionnelle (chemin d'un .cmd/.exe/.ps1).
    Défaut : $env:CERVEAU_ENGINE_CMD. Absente = pas de réindexation.

.PARAMETER LogDir
    Journal du hook. Défaut : $env:CERVEAU_LOG_DIR, sinon
    %LOCALAPPDATA%\the-brain-of-ia\logs (hors vault, hors git).

.NOTES
    Non testé sous Windows par l'auteur du kit. Vérifie $LASTEXITCODE :
    try/catch ne capture pas les échecs des exécutables externes (git).
#>
[CmdletBinding()]
param(
    [string]$VaultPath = $env:CERVEAU_VAULT,
    [switch]$AutoCommit,
    [switch]$Push,
    [string]$EngineCmd = $env:CERVEAU_ENGINE_CMD,
    [string]$LogDir = $env:CERVEAU_LOG_DIR
)

$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$ErrorActionPreference = 'SilentlyContinue'

if (-not $VaultPath) {
    $kitVault = Join-Path (Split-Path $PSScriptRoot -Parent) 'vault'
    if (Test-Path (Join-Path $kitVault 'CERVEAU.md')) { $VaultPath = $kitVault }
    else { $VaultPath = Split-Path $PSScriptRoot -Parent }
}
if (-not $LogDir) {
    $base = if ($env:LOCALAPPDATA) { $env:LOCALAPPDATA } else { $env:TEMP }
    $LogDir = Join-Path $base 'the-brain-of-ia\logs'
}
if (-not (Test-Path $LogDir)) { New-Item -ItemType Directory -Path $LogDir -Force | Out-Null }
$LOG = Join-Path $LogDir 'hook-session-end.log'
$DATE = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'

function Write-HookLog([string]$line) {
    Add-Content -Path $LOG -Value "[$DATE] $line" -Encoding UTF8
}
function New-SystemMessage([string]$texte) {
    return (@{ systemMessage = $texte } | ConvertTo-Json -Compress)
}

# Motifs de secrets critiques (filet déterministe, volontairement conservateur).
$secretPatterns = @(
    '-----BEGIN (RSA |EC |OPENSSH |PGP )?PRIVATE KEY-----',
    '\bAKIA[0-9A-Z]{16}\b',
    '\bghp_[A-Za-z0-9]{20,}\b',
    '\bgithub_pat_[A-Za-z0-9_]{20,}\b',
    '\bsk-[A-Za-z0-9_-]{20,}\b',
    '\bxox[baprs]-[A-Za-z0-9-]{10,}\b',
    '(?i)\b(api[_-]?key|secret|password|mot de passe)\s*[:=]\s*[''"][^''"\s]{8,}[''"]'
)
$sensitiveNames = @('.env', 'credentials.json', 'id_rsa', 'id_ed25519')

function Invoke-Hook {
    if (-not (Test-Path (Join-Path $VaultPath '.git'))) {
        return (New-SystemMessage "Vault : pas de dépôt git dans $VaultPath, sauvegarde automatique impossible.")
    }
    $status = @(git status --porcelain 2>$null)
    if ($status.Count -eq 0) { return '{}' }

    $count = $status.Count
    $script:vaultHadChanges = $true
    $chemins = @($status | ForEach-Object {
        $p = $_.Substring(3).Trim().Trim('"')
        if ($p -match ' -> ') { $p = ($p -split ' -> ')[-1] }
        $p
    })

    # 1. Le cerveau privé ne se commite jamais par automatisme.
    $priveTouche = @($chemins | Where-Object { $_ -replace '\\', '/' -like 'CERVEAU/cerveau-prive/*' })
    if ($priveTouche.Count -gt 0) {
        Write-HookLog "ABORT commit auto : cerveau-prive modifié ($($priveTouche -join ', '))."
        return (New-SystemMessage "Vault NON sauvegardé automatiquement : CERVEAU/cerveau-prive/ est modifié. Décide toi-même ce qui part dans git.")
    }

    # 2. Scan de secrets sur les fichiers modifiés (contenu, pas les suppressions).
    $critiques = @()
    foreach ($rel in $chemins) {
        $nom = Split-Path $rel -Leaf
        if ($sensitiveNames -contains $nom -or $nom -like '*.pem' -or $nom -like '*.key') {
            $critiques += "$rel (fichier sensible)"
            continue
        }
        $plein = Join-Path $VaultPath $rel
        if ((Test-Path $plein -PathType Leaf) -and (Get-Item $plein).Length -lt 2MB) {
            $contenu = Get-Content $plein -Raw -Encoding UTF8 -ErrorAction SilentlyContinue
            if ($contenu) {
                foreach ($pat in $secretPatterns) {
                    if ($contenu -match $pat) { $critiques += "$rel (motif de secret)"; break }
                }
            }
        }
    }
    if ($critiques.Count -gt 0) {
        Write-HookLog "ABORT : secret critique possible dans $($critiques -join ', '). Pas de commit auto."
        return (New-SystemMessage "Vault NON sauvegardé : secret critique possible dans $($critiques -join ', '). Vérifie et retire-le avant tout commit.")
    }

    # 3. Journal automatique de session si >= 3 fichiers modifiés.
    if ($count -ge 3) {
        $dateNow = Get-Date -Format 'yyyy-MM-dd-HHmm'
        $projectMatches = @{}
        foreach ($rel in $chemins) {
            if (($rel -replace '\\', '/') -match '^projects/([^/]+)/') {
                $proj = $Matches[1]
                if (-not $projectMatches.ContainsKey($proj)) { $projectMatches[$proj] = 0 }
                $projectMatches[$proj]++
            }
        }
        $dominantProject = $null; $maxProjCount = 0
        foreach ($k in $projectMatches.Keys) {
            if ($projectMatches[$k] -gt $maxProjCount) { $maxProjCount = $projectMatches[$k]; $dominantProject = $k }
        }
        # Le projet dominant doit concentrer au moins la moitié des modifications.
        if ($dominantProject -and $maxProjCount -ge ($count / 2) -and
            (Test-Path (Join-Path $VaultPath "projects\$dominantProject\logs"))) {
            $logFile = Join-Path $VaultPath "projects\$dominantProject\logs\$dateNow-session-auto.md"
            $logScope = $dominantProject
        } else {
            $logsDir = Join-Path $VaultPath 'logs'
            if (-not (Test-Path $logsDir)) { New-Item -ItemType Directory -Path $logsDir -Force | Out-Null }
            $logFile = Join-Path $logsDir "$dateNow-session-auto.md"
            $logScope = 'global'
        }
        $modifiedFiles = @($status | ForEach-Object { "- `` $($_.Substring(0, 2).Trim()) `` $($_.Substring(3).Trim())" })
        $today = Get-Date -Format 'yyyy-MM-dd'
        $logContent = @"
---
title: Session auto-snapshot $dateNow
tags: [log, session-auto, $logScope]
created: $today
updated: $today
status: active
type: log
---

# Session auto-snapshot $dateNow

> Journal auto-généré par ``hook-session-end.ps1`` ($count fichier(s) modifié(s), périmètre = ``$logScope``).
> Il liste ce qui a changé, pas pourquoi : pour les décisions, écris un vrai journal de session.

## Fichiers modifiés

$($modifiedFiles -join "`n")
"@
        try {
            [System.IO.File]::WriteAllText($logFile, $logContent, [System.Text.UTF8Encoding]::new($false))
            Write-HookLog "Journal auto créé ($logScope, $count fichiers) -> $logFile"
        } catch {
            Write-HookLog "WARN journal auto : $($_.Exception.Message)"
        }
    }

    # 4. Commit / push : uniquement sur activation explicite.
    if (-not $AutoCommit) {
        Write-HookLog "Scan OK, $count fichier(s) modifié(s), commit auto désactivé."
        return (New-SystemMessage "Vault : $count fichier(s) modifié(s), scan de secrets OK. Commit automatique désactivé (voir install.ps1 -EnableAutoCommit) : pense à commiter.")
    }

    git add -A 2>&1 | Out-Null
    if ($LASTEXITCODE -ne 0) {
        Write-HookLog "FAIL git add : exit=$LASTEXITCODE"
        return (New-SystemMessage 'Vault : git add a échoué. Sauvegarde manuelle requise.')
    }
    git commit -m "auto: session end snapshot ($DATE, $count fichier(s))" 2>&1 | Out-Null
    if ($LASTEXITCODE -ne 0) {
        Write-HookLog "FAIL git commit : exit=$LASTEXITCODE"
        return (New-SystemMessage 'Vault : git commit a échoué. Sauvegarde manuelle requise.')
    }

    if (-not $Push) {
        Write-HookLog "Commit local OK ($count fichier(s)), push désactivé."
        return (New-SystemMessage "Vault : $count fichier(s) commité(s) en local. Push désactivé (voir install.ps1 -EnablePush).")
    }

    $remotes = @(git remote 2>$null)
    if ($remotes.Count -eq 0) {
        return (New-SystemMessage 'Vault : commit OK, aucun remote configuré, rien à pousser.')
    }
    $pushSummary = @(); $anyFail = $false
    foreach ($remote in $remotes) {
        if (-not $remote) { continue }
        $ok = $false
        for ($try = 1; $try -le 3; $try++) {
            $pushOut = git push $remote 2>&1
            if ($LASTEXITCODE -eq 0) { $ok = $true; break }
            Write-HookLog "Push $remote tentative $try/3 FAIL : exit=$LASTEXITCODE | $pushOut"
            if ($try -lt 3) { Start-Sleep -Seconds (3 * $try) }
        }
        if ($ok) { $pushSummary += "$remote OK" } else { $anyFail = $true; $pushSummary += "$remote FAIL" }
    }
    $pushStr = $pushSummary -join ', '
    if ($anyFail) {
        return (New-SystemMessage "Vault : commit OK, push partiel ($pushStr). Vérifie les remotes.")
    }
    Write-HookLog "Auto-commit $count fichier(s) + push ($pushStr)."
    return (New-SystemMessage "Vault auto-sauvegardé : $count fichier(s) commit + push ($pushStr).")
}

$script:vaultHadChanges = $false
Push-Location $VaultPath
try { $hookOutput = Invoke-Hook } finally { Pop-Location }

# 5. Réindexation optionnelle, détachée et bridée (1 fois / 10 min max).
if ($EngineCmd -and $script:vaultHadChanges -and (Test-Path $EngineCmd)) {
    try {
        $stamp = Join-Path $LogDir 'last-session-index.txt'
        $recent = (Test-Path $stamp) -and
                  ((Get-Date) - (Get-Item $stamp).LastWriteTime).TotalMinutes -lt 10
        if (-not $recent) {
            Set-Content -Path $stamp -Value (Get-Date -Format 'yyyy-MM-dd HH:mm:ss') -Encoding UTF8
            Start-Process -FilePath $EngineCmd -WorkingDirectory $VaultPath -WindowStyle Hidden | Out-Null
            Write-HookLog "Réindexation lancée (détachée) : $EngineCmd"
        }
    } catch {
        Write-HookLog "WARN réindexation non lancée : $($_.Exception.Message)"
    }
}

Write-Output $hookOutput
exit 0
