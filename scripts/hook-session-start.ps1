<#
.SYNOPSIS
    Hook SessionStart (Claude Code) : injecte un mini-rapport « état du vault »
    dans le contexte au démarrage d'une session.

.DESCRIPTION
    Version générique du kit the-brain-of-ia, réduite par rapport au système
    d'origine : seuls les mécanismes transposables sont gardés.
      - derniers journaux (logs/ et projects/*/logs/) ;
      - état git du vault, nombre de notes en inbox/ ;
      - mémos auto-sauvés récents (inbox/memos-auto.md, voir
        hook-user-prompt-submit.ps1) : c'est ce qui rend un « retiens… »
        retrouvable à la session suivante, sans moteur d'indexation ;
      - continuité optionnelle : CERVEAU/hot.md et CERVEAU/next-action.md
        s'ils existent (fichiers que tu maintiens toi-même) ;
      - alerte si les consolidations proposées s'accumulent
        (inbox/_proposed/, seuil 3) ;
      - watchdog des tâches planifiées du kit (préfixe configurable) :
        jamais exécutée, en échec, ou en retard sur une cadence quotidienne.
    Le dossier CERVEAU/cerveau-prive/ n'est jamais lu par ce script.

    Le hook ne doit jamais bloquer une session : toute erreur est journalisée
    (voir -LogDir) et résumée en fin de rapport, la sortie reste du JSON valide.

.PARAMETER VaultPath
    Racine du vault. Par défaut : $env:CERVEAU_VAULT, sinon le dossier
    « vault » voisin du dossier scripts/ du kit, sinon le dossier parent
    de ce script. install.ps1 passe toujours ce paramètre explicitement.

.PARAMETER Mode
    light (défaut) : alertes + mémos récents + continuité courte.
    full           : rapport complet (journaux, hot cache, next-action).
    off            : démarrage quasi nu (alertes critiques seulement).
    Si CERVEAU/engine-config.json contient { "hook_mode": "..." }, il prime
    sur ce paramètre (réglage sans toucher à la configuration des hooks).

.PARAMETER TaskPrefix
    Préfixe des tâches planifiées surveillées. Défaut : « TheBrainOfIA- »
    (le nom créé par install.ps1).

.PARAMETER SyncClaudeMd
    Si présent et si vault/CLAUDE.md diffère de ~/.claude/CLAUDE.md, copie le
    premier sur le second (source de vérité = vault). Désactivé par défaut :
    écraser un fichier du dossier personnel doit être un choix explicite.

.PARAMETER LogDir
    Dossier du journal d'erreurs du hook. Défaut :
    $env:CERVEAU_LOG_DIR, sinon %LOCALAPPDATA%\the-brain-of-ia\logs.
    Volontairement hors du vault pour ne pas polluer son historique git.

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File .\hook-session-start.ps1 -VaultPath <chemin-du-vault>

.NOTES
    Sortie : JSON { hookSpecificOutput: { hookEventName, additionalContext } }
    attendu par Claude Code. Non testé sous Windows par l'auteur du kit :
    vérifier avec une session réelle après installation.
#>
[CmdletBinding()]
param(
    [string]$VaultPath = $env:CERVEAU_VAULT,
    [ValidateSet('light', 'full', 'off')]
    [string]$Mode = 'light',
    [string]$TaskPrefix = 'TheBrainOfIA-',
    [switch]$SyncClaudeMd,
    [string]$LogDir = $env:CERVEAU_LOG_DIR
)

$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$ErrorActionPreference = 'SilentlyContinue'

# --- Résolution du vault -----------------------------------------------------
if (-not $VaultPath) {
    $kitVault = Join-Path (Split-Path $PSScriptRoot -Parent) 'vault'
    if (Test-Path (Join-Path $kitVault 'CERVEAU.md')) { $VaultPath = $kitVault }
    else { $VaultPath = Split-Path $PSScriptRoot -Parent }
}
if (-not $LogDir) {
    $base = if ($env:LOCALAPPDATA) { $env:LOCALAPPDATA } else { $env:TEMP }
    $LogDir = Join-Path $base 'the-brain-of-ia\logs'
}

$Error.Clear()
$hookErreurs = @()

function Get-SansFrontmatter([string]$Path) {
    if (-not (Test-Path $Path)) { return '' }
    $contenu = Get-Content $Path -Raw -Encoding UTF8 -ErrorAction SilentlyContinue
    if (-not $contenu) { return '' }
    return ($contenu -replace '(?s)^---\s*\r?\n.*?\r?\n---\s*\r?\n', '').Trim()
}

# --- Mode éventuellement réglé dans le vault ---------------------------------
$cfgMoteur = Join-Path $VaultPath 'CERVEAU\engine-config.json'
if (Test-Path $cfgMoteur) {
    try {
        $m = (Get-Content $cfgMoteur -Raw -Encoding UTF8 | ConvertFrom-Json).hook_mode
        if ($m -in @('light', 'full', 'off')) { $Mode = $m }
    } catch { $hookErreurs += "engine-config.json illisible : $($_.Exception.Message)" }
}

# --- Synchronisation optionnelle de CLAUDE.md --------------------------------
if ($SyncClaudeMd) {
    $claudeHome  = Join-Path $env:USERPROFILE '.claude\CLAUDE.md'
    $claudeVault = Join-Path $VaultPath 'CLAUDE.md'
    if ((Test-Path $claudeHome) -and (Test-Path $claudeVault)) {
        $hashHome  = (Get-FileHash $claudeHome  -Algorithm SHA256).Hash
        $hashVault = (Get-FileHash $claudeVault -Algorithm SHA256).Hash
        if ($hashHome -ne $hashVault) {
            try { Copy-Item $claudeVault $claudeHome -Force }
            catch { $hookErreurs += "sync CLAUDE.md vault -> dossier personnel ÉCHOUÉE : $($_.Exception.Message)" }
        }
    }
}

# --- État de base -------------------------------------------------------------
$logs = Get-ChildItem -Path (Join-Path $VaultPath 'logs') -Filter '*.md' -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending | Select-Object -First 3 |
        ForEach-Object { "- $($_.Name)" }

$projectLogs = Get-ChildItem -Path (Join-Path $VaultPath 'projects') -Recurse -Filter '*.md' -ErrorAction SilentlyContinue |
               Where-Object { $_.FullName -like '*\logs\*' } |
               Sort-Object LastWriteTime -Descending | Select-Object -First 3 |
               ForEach-Object {
                   $proj = ($_.FullName -split '\\projects\\')[1].Split('\')[0]
                   "- [$proj] $($_.Name)"
               }

$dirtyCount = 0
if (Test-Path (Join-Path $VaultPath '.git')) {
    Push-Location $VaultPath
    try { $gitStatus = git status --porcelain 2>$null } finally { Pop-Location }
    $dirtyCount = if ($gitStatus) { ($gitStatus | Measure-Object -Line).Lines } else { 0 }
}

$inboxCount = (Get-ChildItem (Join-Path $VaultPath 'inbox') -Filter '*.md' -File -ErrorAction SilentlyContinue |
               Where-Object { $_.Name -ne 'README.md' } | Measure-Object).Count

# --- Mémos auto-sauvés récents (le « retiens… » des sessions passées) --------
$memosSection = ''
$memosPath = Join-Path $VaultPath 'inbox\memos-auto.md'
if (Test-Path $memosPath) {
    $lignes = Get-Content $memosPath -Encoding UTF8 -ErrorAction SilentlyContinue |
              Where-Object { $_ -match '^- \*\*' } | Select-Object -First 20
    if ($lignes) {
        $memosSection = "`n[MÉMOS AUTO-SAUVÉS RÉCENTS - inbox/memos-auto.md, candidats à valider]`n" +
                        ($lignes -join "`n") + "`n"
    }
}

# --- Continuité optionnelle : hot.md / next-action.md ------------------------
$hotCache = Get-SansFrontmatter (Join-Path $VaultPath 'CERVEAU\hot.md')
$hotStaleWarning = ''
$hotPath = Join-Path $VaultPath 'CERVEAU\hot.md'
if (Test-Path $hotPath) {
    $hotMtime = (Get-Item $hotPath).LastWriteTime
    $hoursOld = [Math]::Round(((Get-Date) - $hotMtime).TotalHours, 1)
    $newerFiles = @()
    foreach ($root in @((Join-Path $VaultPath 'logs'), (Join-Path $VaultPath 'projects'))) {
        if (Test-Path $root) {
            $newerFiles += Get-ChildItem -Path $root -Recurse -Filter '*.md' -ErrorAction SilentlyContinue |
                           Where-Object { $_.LastWriteTime -gt $hotMtime } | Select-Object -First 5
        }
    }
    if ($hoursOld -gt 12 -and $newerFiles.Count -gt 0) {
        $exemples = ($newerFiles | ForEach-Object {
            '      - ' + $_.FullName.Replace("$VaultPath\", '')
        }) -join "`n"
        $hotStaleWarning = "`n`n[!! CONTINUITÉ POSSIBLEMENT PÉRIMÉE]`n" +
            "CERVEAU/hot.md a $hoursOld h et des fichiers plus récents le contredisent peut-être :`n$exemples`n"
    }
}
$nextAction = Get-SansFrontmatter (Join-Path $VaultPath 'CERVEAU\next-action.md')

# --- Watchdog des tâches planifiées du kit -----------------------------------
# Une tâche de nuit en panne silencieuse est le mode d'échec classique de ce
# type de système : on vérifie le résultat, pas seulement l'existence.
$watchdogAlertes = @()
try {
    $taches = Get-ScheduledTask -TaskName "$TaskPrefix*" -ErrorAction SilentlyContinue |
              Where-Object { $_.State -ne 'Disabled' }
    foreach ($t in $taches) {
        $info = Get-ScheduledTaskInfo -TaskName $t.TaskName -TaskPath $t.TaskPath -ErrorAction SilentlyContinue
        if (-not $info) { continue }
        $jamaisRun = ($info.LastRunTime -lt [DateTime]'2005-01-01')
        if ($jamaisRun) {
            # Une tâche quotidienne qui n'a jamais tourné mérite une alerte ;
            # laisse-lui quand même son premier créneau après installation.
            if ($t.Date -and ((Get-Date) - $t.Date).TotalHours -gt 48) {
                $watchdogAlertes += "  /!\ $($t.TaskName) : n'a JAMAIS tourné"
            }
        } elseif ($info.LastTaskResult -ne 0 -and $info.LastTaskResult -ne 267009) {
            # 267009 = tâche actuellement en cours d'exécution.
            $watchdogAlertes += "  /!\ $($t.TaskName) : dernier run en ÉCHEC (code $($info.LastTaskResult)) le $($info.LastRunTime.ToString('yyyy-MM-dd HH:mm'))"
        } elseif (((Get-Date) - $info.LastRunTime).TotalHours -gt 48) {
            $watchdogAlertes += "  /!\ $($t.TaskName) : dernier run le $($info.LastRunTime.ToString('yyyy-MM-dd')) (cadence quotidienne dépassée)"
        }
    }
} catch { $hookErreurs += "watchdog tâches : $($_.Exception.Message)" }
$watchdogSection = ''
if ($watchdogAlertes.Count -gt 0) {
    $watchdogSection = "`n[!! WATCHDOG AUTOMATISATIONS - tâche(s) en panne silencieuse]`n" +
        ($watchdogAlertes -join "`n") +
        "`nRappel : les tâches ne tournent que si le PC est allumé à l'heure planifiée.`n"
}

# --- Backlog de consolidations proposées --------------------------------------
$backlogSection = ''
$proposedDir = Join-Path $VaultPath 'inbox\_proposed'
if (Test-Path $proposedDir) {
    $consos = @(Get-ChildItem -Path $proposedDir -Filter '*.md' -File -ErrorAction SilentlyContinue)
    if ($consos.Count -ge 3) {
        $plusVieille = $consos | Sort-Object LastWriteTime | Select-Object -First 1
        $joursVieux = [int]((Get-Date) - $plusVieille.LastWriteTime).TotalDays
        $backlogSection = "`n[!! BACKLOG CONSOLIDATIONS]`n" +
            "  $($consos.Count) consolidation(s) non traitée(s) dans inbox/_proposed (la plus vieille : $joursVieux j).`n" +
            "  À relire et intégrer/archiver : le système continue de proposer tant qu'elles traînent.`n"
    }
}

# --- Rapport ------------------------------------------------------------------
$horodatage = (Get-Date).ToString('yyyy-MM-dd HH:mm')
if ($Mode -eq 'off') {
    $report = "=== Vault ($horodatage) - démarrage quasi nu ===`n$watchdogSection$backlogSection"
} elseif ($Mode -eq 'light') {
    $report = @"
=== État du vault ($horodatage) - mode léger ===
$memosSection$watchdogSection$backlogSection$hotStaleWarning
Vault git : $(if ($dirtyCount -eq 0) { 'propre' } else { "$dirtyCount fichier(s) modifié(s) non commité(s)" }) ; inbox : $inboxCount note(s) à traiter.
Rappel : « retiens… » écrit un mémo automatiquement ; tout apprentissage durable passe par un candidat dans inbox/, validé par l'humain.
"@
} else {
    $report = @"
=== État du vault ($horodatage) - mode complet ===
$memosSection$watchdogSection$backlogSection$hotStaleWarning
[PROCHAINE ACTION - CERVEAU/next-action.md, si maintenu]
$nextAction

[CONTINUITÉ - CERVEAU/hot.md, si maintenu]
$hotCache

[ÉTAT GLOBAL]
Derniers journaux :
$($logs -join "`n")

Derniers journaux de projets :
$($projectLogs -join "`n")

Vault git : $(if ($dirtyCount -eq 0) { 'propre' } else { "$dirtyCount fichier(s) modifié(s) non commité(s)" })
Inbox : $inboxCount note(s) à traiter
"@
}

# --- Journaliser ce que le hook a avalé ---------------------------------------
$avalees = @($Error | ForEach-Object {
    try { "ligne $($_.InvocationInfo.ScriptLineNumber) : $($_.Exception.Message)" } catch { "$_" }
} | Select-Object -Unique)
if ($hookErreurs.Count -gt 0 -or $avalees.Count -gt 0) {
    try {
        if (-not (Test-Path $LogDir)) { New-Item -ItemType Directory -Path $LogDir -Force | Out-Null }
        $errLog = Join-Path $LogDir 'hook-session-start.err.log'
        if ((Test-Path $errLog) -and ((Get-Item $errLog).Length -gt 500KB)) {
            Set-Content -Path $errLog -Value "(journal tronqué le $((Get-Date).ToString('yyyy-MM-dd')))" -Encoding UTF8
        }
        $bloc = @("[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] hook SessionStart : $($hookErreurs.Count) erreur(s) sur résultat attendu, $($avalees.Count) avalée(s)")
        $bloc += @($hookErreurs | ForEach-Object { "  !! $_" })
        $bloc += @($avalees | ForEach-Object { "  - $_" })
        Add-Content -Path $errLog -Value $bloc -Encoding UTF8
    } catch { }
    $report += "`n[HOOK - erreurs internes : $($hookErreurs.Count) sur résultat attendu, $($avalees.Count) avalée(s) ; détail dans le journal du hook]`n"
    if ($hookErreurs.Count -gt 0) { $report += (($hookErreurs | ForEach-Object { "  !! $_" }) -join "`n") + "`n" }
}

$output = @{
    hookSpecificOutput = @{
        hookEventName     = 'SessionStart'
        additionalContext = $report
    }
} | ConvertTo-Json -Depth 4 -Compress

Write-Output $output
exit 0
