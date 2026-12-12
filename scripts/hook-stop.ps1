<#
.SYNOPSIS
    Hook Stop (Claude Code) : à la fin de chaque réponse, scan de secrets,
    journal automatique et — seulement si tu l'as activé — commit (et push)
    du vault.

.DESCRIPTION
    Version générique du kit the-brain-of-ia. Enregistré sur Stop et non
    sur SessionEnd : à la fermeture, Claude Code ne laisse qu'une fenêtre
    très courte aux hooks SessionEnd, que le démarrage de PowerShell
    consomme presque entièrement (« Hook cancelled »). Stop, lui,
    attend la fin du hook. Si le vault contient des modifications non
    commitées :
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
         UN journal par session (session_id lu sur stdin) : créé à la
         première réponse qui atteint le seuil, puis complété aux réponses
         suivantes, jamais dupliqué.
      4. Commit local UNIQUEMENT avec -AutoCommit. Push UNIQUEMENT avec
         -Push (qui exige -AutoCommit) : aucun acte sortant par défaut,
         conformément au principe du kit. install.ps1 expose ces choix
         en options explicites (-EnableAutoCommit, -EnablePush). Une seule
         tentative de push par réponse, sans attente : un push raté est
         repris à la réponse suivante, même sans nouvelle modification.
      5. Réindexation optionnelle : si -EngineCmd (ou $env:CERVEAU_ENGINE_CMD)
         désigne une commande, elle est lancée détachée, au plus une fois
         par tranche de 10 minutes, seulement si le vault a changé.

    Termine toujours sur exit 0, sans jamais bloquer l'arrêt de Claude
    (pas de « decision: block ») : un abort ou une erreur sont des cas
    gérés, pas des défaillances du hook. Le résultat est rendu en JSON
    { systemMessage } pour Claude Code ; un avertissement identique au
    précédent dans la même session n'est pas répété. L'état par session
    (journal en cours, dernier message) est gardé hors du vault, dans
    <LogDir>\sessions\, et purgé après 7 jours.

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
    Éprouvé sous Windows (PowerShell 5.1) par un banc d'essai sur un vault
    git jetable. Vérifie $LASTEXITCODE : try/catch ne capture pas les échecs
    des exécutables externes (git).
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
$LOG = Join-Path $LogDir 'hook-stop.log'
$DATE = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'

# Entrée de Claude Code (JSON sur stdin) : seul session_id sert ici. Lue
# seulement si stdin est redirigé (un lancement à la main n'attend rien).
$sessionId = ''
if ([Console]::IsInputRedirected) {
    try {
        [Console]::InputEncoding = [System.Text.UTF8Encoding]::new($false)
        $raw = [Console]::In.ReadToEnd()
        if ($raw) { $sessionId = [string](($raw | ConvertFrom-Json).session_id) }
    } catch { $sessionId = '' }
}
$sessionKey = $sessionId -replace '[^A-Za-z0-9-]', ''
if (-not $sessionKey) { $sessionKey = 'manuel' }
if ($sessionKey.Length -gt 8) { $sessionKey = $sessionKey.Substring(0, 8) }

# État par session, hors vault : journal en cours et dernier message affiché.
$stateDir = Join-Path $LogDir 'sessions'
if (-not (Test-Path $stateDir)) { New-Item -ItemType Directory -Path $stateDir -Force | Out-Null }
Get-ChildItem -Path $stateDir -Filter 'stop-*.json' -File |
    Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-7) } | Remove-Item -Force
# $STATE_FILE et non $STATE : PowerShell ne distingue pas $STATE de $state.
$STATE_FILE = Join-Path $stateDir "stop-$sessionKey.json"
$state = $null
if (Test-Path $STATE_FILE) {
    try { $state = Get-Content $STATE_FILE -Raw -Encoding UTF8 | ConvertFrom-Json } catch { $state = $null }
}
if (-not $state) { $state = [pscustomobject]@{} }
foreach ($k in @('journal', 'scope', 'stamp', 'created', 'lastMessage')) {
    if (-not ($state.PSObject.Properties.Name -contains $k)) {
        $state | Add-Member -NotePropertyName $k -NotePropertyValue ''
    }
}
function Save-State {
    [System.IO.File]::WriteAllText($STATE_FILE, ($state | ConvertTo-Json -Compress),
        [System.Text.UTF8Encoding]::new($false))
}
# Un journal auto ne compte pas comme une modification (sinon il s'entretient lui-même).
function Test-JournalAuto([string]$rel) {
    return (($rel -replace '\\', '/') -match '(^|/)logs/[^/]*-session-auto(-[A-Za-z0-9-]+)?\.md$')
}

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
    # -uall : chaque fichier d'un dossier nouveau est listé (donc scanné) ;
    # core.quotePath=false : un nom accentué reste un vrai chemin.
    $status = @(git -c core.quotePath=false status --porcelain -uall 2>$null | Where-Object { $_ })
    $lignes = @($status | ForEach-Object {
        $p = $_.Substring(3).Trim().Trim('"')
        if ($p -match ' -> ') { $p = ($p -split ' -> ')[-1] }
        [pscustomobject]@{ code = $_.Substring(0, 2).Trim(); chemin = $p }
    })
    $chemins = @($lignes | Where-Object { -not (Test-JournalAuto $_.chemin) } | ForEach-Object { $_.chemin })
    if ($chemins.Count -eq 0) { return (Invoke-PushEnRetard) }

    $count = $chemins.Count
    $script:vaultHadChanges = $true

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

    # 3. Journal automatique de session si >= 3 fichiers modifiés : un seul
    #    par session, créé une fois puis complété (Stop part à chaque réponse).
    if ($count -ge 3) {
        $logFile = $state.journal; $logScope = $state.scope
        $dateNow = $state.stamp;   $created = $state.created
        if (-not $logFile) {
            $dateNow = Get-Date -Format 'yyyy-MM-dd-HHmm'
            $created = Get-Date -Format 'yyyy-MM-dd'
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
                $logFile = Join-Path $VaultPath "projects\$dominantProject\logs\$dateNow-session-auto-$sessionKey.md"
                $logScope = $dominantProject
            } else {
                $logsDir = Join-Path $VaultPath 'logs'
                if (-not (Test-Path $logsDir)) { New-Item -ItemType Directory -Path $logsDir -Force | Out-Null }
                $logFile = Join-Path $logsDir "$dateNow-session-auto-$sessionKey.md"
                $logScope = 'global'
            }
            $state.journal = $logFile; $state.scope = $logScope
            $state.stamp = $dateNow;   $state.created = $created
        }
        # Fusion : ce que le journal listait déjà + ce qui est modifié maintenant.
        $entrees = [ordered]@{}
        if (Test-Path $logFile) {
            foreach ($l in @(Get-Content $logFile -Encoding UTF8)) {
                if ($l -match '^- `\s*(\S*)\s*` (.+)$') { $entrees[$Matches[2]] = $l }
            }
        }
        foreach ($ligne in $lignes) {
            if (Test-JournalAuto $ligne.chemin) { continue }
            $entrees[$ligne.chemin] = "- `` $($ligne.code) `` $($ligne.chemin)"
        }
        $today = Get-Date -Format 'yyyy-MM-dd'
        $logContent = @"
---
title: Session auto-snapshot $dateNow
tags: [log, session-auto, $logScope]
created: $created
updated: $today
status: active
type: log
---

# Session auto-snapshot $dateNow

> Journal auto-généré par ``hook-stop.ps1`` ($($entrees.Count) fichier(s) modifié(s) pendant la session, périmètre = ``$logScope``).
> Il liste ce qui a changé, pas pourquoi : pour les décisions, écris un vrai journal de session.

## Fichiers modifiés

$(@($entrees.Values) -join "`n")
"@
        try {
            [System.IO.File]::WriteAllText($logFile, $logContent, [System.Text.UTF8Encoding]::new($false))
            Write-HookLog "Journal auto écrit ($logScope, $($entrees.Count) fichiers) -> $logFile"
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
    git commit -m "auto: snapshot fin de réponse ($DATE, $count fichier(s))" 2>&1 | Out-Null
    if ($LASTEXITCODE -ne 0) {
        Write-HookLog "FAIL git commit : exit=$LASTEXITCODE"
        return (New-SystemMessage 'Vault : git commit a échoué. Sauvegarde manuelle requise.')
    }
    $script:messageAction = $true

    if (-not $Push) {
        Write-HookLog "Commit local OK ($count fichier(s)), push désactivé."
        return (New-SystemMessage "Vault : $count fichier(s) commité(s) en local. Push désactivé (voir install.ps1 -EnablePush).")
    }
    return (Invoke-Push "$count fichier(s) commit")
}

# Push : une tentative par remote, sans attente (Stop bloque la fin de la
# réponse ; la réponse suivante retentera via Invoke-PushEnRetard).
function Invoke-Push([string]$quoi) {
    $remotes = @(git remote 2>$null | Where-Object { $_ })
    if ($remotes.Count -eq 0) {
        return (New-SystemMessage 'Vault : commit OK, aucun remote configuré, rien à pousser.')
    }
    $pushSummary = @(); $anyFail = $false
    foreach ($remote in $remotes) {
        # 'Continue' le temps du push : sous 'SilentlyContinue', PowerShell
        # avale la sortie d'erreur de git et le journal perd la raison.
        $eap = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
        $pushOut = (git push $remote 2>&1 | ForEach-Object { "$_" }) -join ' '
        $pushCode = $LASTEXITCODE
        $ErrorActionPreference = $eap
        if ($pushCode -eq 0) { $pushSummary += "$remote OK" }
        else {
            Write-HookLog "Push $remote FAIL : exit=$pushCode | $pushOut"
            $anyFail = $true; $pushSummary += "$remote FAIL"
        }
    }
    $pushStr = $pushSummary -join ', '
    if ($anyFail) {
        return (New-SystemMessage "Vault : $quoi OK, push partiel ($pushStr) : nouvel essai à la prochaine réponse.")
    }
    $script:messageAction = $true
    Write-HookLog "Auto-sauvegarde : $quoi + push ($pushStr)."
    return (New-SystemMessage "Vault auto-sauvegardé : $quoi + push ($pushStr).")
}

# Vault propre mais commits pas encore poussés (push raté plus tôt) : on retente.
function Invoke-PushEnRetard {
    if (-not ($AutoCommit -and $Push)) { return '{}' }
    $ahead = git rev-list --count '@{u}..HEAD' 2>$null
    if ($LASTEXITCODE -ne 0 -or -not $ahead -or [int]$ahead -le 0) { return '{}' }
    return (Invoke-Push "$ahead commit(s) en attente")
}

$script:vaultHadChanges = $false
$script:messageAction = $false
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

# Un avertissement identique au précédent (même session) n'est pas répété à
# chaque réponse ; un commit ou un push réussi est toujours signalé. Vault
# propre : on oublie le dernier message, pour signaler la prochaine reprise.
if (-not $hookOutput -or $hookOutput -eq '{}') {
    $hookOutput = '{}'; $state.lastMessage = ''
} elseif (-not $script:messageAction) {
    if ($state.lastMessage -eq $hookOutput) { $hookOutput = '{}' }
    else { $state.lastMessage = $hookOutput }
}
try { Save-State } catch { Write-HookLog "WARN état de session non écrit : $($_.Exception.Message)" }

Write-Output $hookOutput
exit 0
