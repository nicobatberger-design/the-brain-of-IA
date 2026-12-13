<#
.SYNOPSIS
    Installation du kit the-brain-of-ia : hooks Claude Code + tâche de nuit,
    en une commande, de façon idempotente et réversible.

.DESCRIPTION
    Ce que fait ce script (et rien d'autre) :
      1. Vérifie les prérequis : Windows, PowerShell, git, dossier Claude
         Code, structure du vault, présence des scripts du kit.
      2. Crée les dossiers manquants du vault (inbox/_proposed, logs, …)
         sans jamais écraser un fichier existant.
      3. Définit la variable d'environnement utilisateur CERVEAU_VAULT
         (les scripts la lisent ; le chemin du vault est aussi passé
         explicitement dans chaque commande de hook).
      4. Fusionne les trois hooks dans ~/.claude/settings.json :
         SessionStart, UserPromptSubmit, Stop. Les réglages et hooks
         existants sont préservés ; les anciennes entrées du kit sont
         remplacées (relancer l'installation ne duplique rien), y compris
         l'ancien hook SessionEnd des premières versions du kit.
         Une sauvegarde horodatée de settings.json est faite avant écriture.
      5. Crée (ou recrée) la tâche planifiée quotidienne
         « TheBrainOfIA-Consolidation » qui lance consolidation-nightly.ps1
         sous ton compte, sans élévation, avec rattrapage si le PC était
         éteint à l'heure prévue.

    Choix de sécurité par défaut :
      - aucun commit automatique, aucun push (options explicites ci-dessous) ;
      - consolidation par modèle LOCAL (ollama) : rien n'est envoyé à un
        fournisseur cloud sans -Provider gemini/anthropic explicite ;
      - les commandes de hook utilisent -ExecutionPolicy Bypass : c'est ce
        qui permet aux scripts non signés du kit de tourner, et c'est aussi
        un contournement de la politique d'exécution pour ces trois scripts
        précis. Si ta politique d'entreprise l'interdit, ne lance pas ce
        script : signe les scripts ou demande à ton administrateur.

    -WhatIf simule tout sans rien écrire. -Uninstall retire les hooks du kit
    et la tâche planifiée (le vault et ses notes ne sont jamais touchés).

.PARAMETER VaultPath
    Racine de ton vault. Défaut : le dossier « vault » voisin de scripts/
    dans le kit cloné. Pointe-le vers ton vrai vault si tu l'as déplacé.

.PARAMETER ClaudeSettingsPath
    Défaut : $env:USERPROFILE\.claude\settings.json

.PARAMETER ConsolidationTime
    Heure quotidienne de la tâche de nuit, format HH:mm. Défaut : 03:00.
    Choisis une heure où le PC est en général allumé.

.PARAMETER Provider
    Fournisseur de modèle pour la consolidation de nuit :
    ollama (défaut, local), gemini ou anthropic (cloud : le contenu des
    notes collectées sera envoyé au fournisseur, clé via variable
    d'environnement GEMINI_API_KEY / ANTHROPIC_API_KEY).

.PARAMETER EnableAutoCommit
    Active le commit local automatique à la fin de chaque réponse de Claude
    (hook Stop, après scan de secrets). Désactivé par défaut.

.PARAMETER EnablePush
    Active en plus le push vers les remotes du vault. Exige
    -EnableAutoCommit. Désactivé par défaut : aucun acte sortant sans
    choix explicite.

.PARAMETER SyncClaudeMd
    Active la copie vault/CLAUDE.md -> ~/.claude/CLAUDE.md au démarrage
    quand ils diffèrent. Désactivé par défaut.

.PARAMETER SkipScheduledTask
    N'installe que les hooks, sans la tâche de nuit.

.PARAMETER Uninstall
    Retire les hooks du kit de settings.json et supprime la tâche
    planifiée. Ne touche ni au vault, ni à CERVEAU_VAULT.

.EXAMPLE
    # Simulation, rien n'est écrit :
    powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1 -WhatIf

.EXAMPLE
    # Installation standard (modèle local, aucun commit automatique) :
    powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1

.EXAMPLE
    # Vault déplacé, consolidation à 23:30, commit local automatique :
    powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1 -VaultPath <chemin-du-vault> -ConsolidationTime 23:30 -EnableAutoCommit

.EXAMPLE
    # Désinstallation :
    powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1 -Uninstall

.NOTES
    Idempotent : relancer avec les mêmes options ne change rien de plus ;
    relancer avec d'autres options met hooks et tâche à jour.
    Éprouvé sous Windows (PowerShell 5.1) : simulation, installation, relance,
    désinstallation, migration, et le 13/12/2026 l'inscription réelle de la
    tâche (compte courant, sans élévation) puis son lancement par le
    Planificateur. Commence quand même par -WhatIf, puis vérifie
    settings.json et la tâche créée.
#>
[CmdletBinding(SupportsShouldProcess = $true, ConfirmImpact = 'Medium')]
param(
    [string]$VaultPath,
    [string]$ClaudeSettingsPath = (Join-Path $env:USERPROFILE '.claude\settings.json'),
    [ValidatePattern('^\d{2}:\d{2}$')]
    [string]$ConsolidationTime = '03:00',
    [ValidateSet('ollama', 'gemini', 'anthropic')]
    [string]$Provider = 'ollama',
    [switch]$EnableAutoCommit,
    [switch]$EnablePush,
    [switch]$SyncClaudeMd,
    [switch]$SkipScheduledTask,
    [switch]$Uninstall
)

$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$ErrorActionPreference = 'Stop'

$TASK_NAME = 'TheBrainOfIA-Consolidation'
$HOOK_SCRIPTS = @{
    'SessionStart'     = 'hook-session-start.ps1'
    'UserPromptSubmit' = 'hook-user-prompt-submit.ps1'
    'Stop'             = 'hook-stop.ps1'
}
$HOOK_EVENTS = @('SessionStart', 'UserPromptSubmit', 'Stop')
# Anciens scripts du kit : leurs entrées sont retirées (migration). Le hook de
# fin, d'abord sur SessionEnd (hook-session-end.ps1), est passé sur Stop :
# Claude Code coupe les hooks SessionEnd à la fermeture avant qu'ils finissent.
$LEGACY_SCRIPTS = @('hook-session-end.ps1')

if (-not $VaultPath) {
    $VaultPath = Join-Path (Split-Path $PSScriptRoot -Parent) 'vault'
}
$VaultPath = [System.IO.Path]::GetFullPath($VaultPath)

function Write-Etape([string]$texte) { Write-Host "`n== $texte" -ForegroundColor Cyan }
function Write-Ok([string]$texte)    { Write-Host "   OK    $texte" -ForegroundColor Green }
function Write-Warn([string]$texte)  { Write-Host "   WARN  $texte" -ForegroundColor Yellow }

# ============================================================
# Désinstallation
# ============================================================
# Un hook appartient au kit si sa commande contient le chemin COMPLET du script
# du kit (pas seulement son nom) : un hook de l'utilisateur qui porte le même
# nom de fichier ailleurs sur le disque n'est jamais touché.
function Test-KitCommand([string]$command, [string]$kitScript) {
    if (-not $command) { return $false }
    return $command.IndexOf($kitScript, [StringComparison]::OrdinalIgnoreCase) -ge 0
}

# Retire de $settings.hooks, sur TOUS les événements, chaque hook dont la
# commande désigne un script du kit, actuel ou ancien. Un événement sans hook
# du kit n'est pas réécrit. Renvoie le nombre de hooks retirés.
function Remove-KitEntries($settings) {
    if (-not $settings.hooks) { return 0 }
    $kitScripts = @(@($HOOK_SCRIPTS.Values) + $LEGACY_SCRIPTS | ForEach-Object { Join-Path $PSScriptRoot $_ })
    $retires = 0
    foreach ($eventName in @($settings.hooks.PSObject.Properties.Name)) {
        $kept = @(); $retiresIci = 0
        foreach ($entry in @($settings.hooks.$eventName)) {
            if ($null -eq $entry) { continue }
            if (-not $entry.hooks) { $kept += $entry; continue }
            $hooksKept = @($entry.hooks | Where-Object {
                $cmd = $_.command
                -not @($kitScripts | Where-Object { Test-KitCommand $cmd $_ }).Count
            })
            $retiresIci += (@($entry.hooks).Count - $hooksKept.Count)
            if ($hooksKept.Count -gt 0) { $entry.hooks = $hooksKept; $kept += $entry }
        }
        if ($retiresIci -eq 0) { continue }
        $retires += $retiresIci
        if ($kept.Count -gt 0) { $settings.hooks.$eventName = $kept }
        else { $settings.hooks.PSObject.Properties.Remove($eventName) }
    }
    return $retires
}

function Remove-KitHooks {
    param([string]$SettingsPath)
    if (-not (Test-Path $SettingsPath)) { Write-Warn "settings.json introuvable : $SettingsPath"; return }
    $settings = Get-Content $SettingsPath -Raw -Encoding UTF8 | ConvertFrom-Json
    $retires = Remove-KitEntries $settings
    if ($retires -eq 0) { Write-Ok 'Aucun hook du kit dans settings.json, rien à retirer.'; return }
    if ($PSCmdlet.ShouldProcess($SettingsPath, "Retirer $retires hook(s) du kit")) {
        $backup = "$SettingsPath.bak-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
        Copy-Item $SettingsPath $backup
        [System.IO.File]::WriteAllText($SettingsPath,
            ($settings | ConvertTo-Json -Depth 20), [System.Text.UTF8Encoding]::new($false))
        Write-Ok "$retires hook(s) du kit retiré(s). Sauvegarde : $backup"
    }
}

if ($Uninstall) {
    Write-Etape 'Désinstallation du kit (vault intact)'
    Remove-KitHooks -SettingsPath $ClaudeSettingsPath
    $existing = Get-ScheduledTask -TaskName $TASK_NAME -ErrorAction SilentlyContinue
    if ($existing) {
        if ($PSCmdlet.ShouldProcess($TASK_NAME, 'Supprimer la tâche planifiée')) {
            Unregister-ScheduledTask -TaskName $TASK_NAME -Confirm:$false
            Write-Ok "Tâche '$TASK_NAME' supprimée."
        }
    } else {
        Write-Ok "Tâche '$TASK_NAME' absente, rien à supprimer."
    }
    Write-Host "`nDésinstallation terminée. Ton vault, tes notes et la variable CERVEAU_VAULT sont inchangés."
    exit 0
}

# ============================================================
# 1. Prérequis
# ============================================================
Write-Etape 'Vérification des prérequis'
if ($env:OS -ne 'Windows_NT') {
    Write-Host 'ERREUR : ce kit est Windows d''abord (PowerShell, tâches planifiées).' -ForegroundColor Red
    exit 1
}
Write-Ok "Windows, PowerShell $($PSVersionTable.PSVersion)"

if (Get-Command git -ErrorAction SilentlyContinue) { Write-Ok 'git présent' }
else { Write-Warn 'git introuvable : le hook Stop ne pourra ni scanner ni commiter. Installe git puis relance.' }

foreach ($name in @($HOOK_SCRIPTS.Values) + @('consolidation-nightly.ps1', 'vault-doctor.ps1')) {
    $p = Join-Path $PSScriptRoot $name
    if (-not (Test-Path $p)) {
        Write-Host "ERREUR : script du kit introuvable : $p" -ForegroundColor Red
        exit 1
    }
}
Write-Ok 'Scripts du kit présents'

if (-not (Test-Path $VaultPath)) {
    Write-Host "ERREUR : vault introuvable : $VaultPath (utilise -VaultPath)" -ForegroundColor Red
    exit 1
}
Write-Ok "Vault : $VaultPath"
if (-not (Test-Path (Join-Path $VaultPath '.git'))) {
    Write-Warn 'Le vault n''est pas un dépôt git. Initialise-le toi-même (dépôt privé que tu contrôles) : le kit ne le fait pas à ta place.'
}

$claudeDir = Split-Path $ClaudeSettingsPath -Parent
if (-not (Test-Path $claudeDir)) {
    Write-Warn "Dossier Claude Code absent ($claudeDir) : il sera créé. Vérifie que Claude Code est installé."
}

if ($EnablePush -and -not $EnableAutoCommit) {
    Write-Host 'ERREUR : -EnablePush exige -EnableAutoCommit.' -ForegroundColor Red
    exit 1
}
if ($Provider -eq 'gemini' -and -not $env:GEMINI_API_KEY -and
    -not [Environment]::GetEnvironmentVariable('GEMINI_API_KEY', 'User')) {
    Write-Warn 'GEMINI_API_KEY absente : la consolidation basculera sur le modèle local tant qu''elle n''est pas définie (variable d''environnement, jamais dans le vault).'
}
if ($Provider -eq 'anthropic' -and -not $env:ANTHROPIC_API_KEY -and
    -not [Environment]::GetEnvironmentVariable('ANTHROPIC_API_KEY', 'User')) {
    Write-Warn 'ANTHROPIC_API_KEY absente : la consolidation échouera tant qu''elle n''est pas définie (variable d''environnement, jamais dans le vault).'
}
if ($Provider -ne 'ollama') {
    Write-Warn "Fournisseur cloud '$Provider' : le contenu des notes collectées chaque nuit lui sera envoyé. Le modèle local (ollama) est le défaut pour cette raison."
}

# ============================================================
# 2. Structure du vault (création sans écrasement)
# ============================================================
Write-Etape 'Structure du vault'
foreach ($dir in @('permanent', 'projects', 'logs', 'inbox', 'inbox\_proposed',
                   'templates', 'CERVEAU', 'CERVEAU\cerveau-prive')) {
    $p = Join-Path $VaultPath $dir
    if (-not (Test-Path $p)) {
        if ($PSCmdlet.ShouldProcess($p, 'Créer le dossier')) {
            New-Item -ItemType Directory -Path $p -Force | Out-Null
            Write-Ok "Créé : $dir/"
        }
    }
}
Write-Ok 'Structure en place (aucun fichier existant écrasé)'

# ============================================================
# 3. Variable d'environnement CERVEAU_VAULT
# ============================================================
Write-Etape 'Variable CERVEAU_VAULT'
$currentEnv = [Environment]::GetEnvironmentVariable('CERVEAU_VAULT', 'User')
if ($currentEnv -eq $VaultPath) {
    Write-Ok "Déjà définie : $VaultPath"
} elseif ($PSCmdlet.ShouldProcess('CERVEAU_VAULT (utilisateur)', "Définir à $VaultPath")) {
    [Environment]::SetEnvironmentVariable('CERVEAU_VAULT', $VaultPath, 'User')
    $env:CERVEAU_VAULT = $VaultPath
    Write-Ok "Définie : $VaultPath (les nouvelles sessions la verront)"
}

# ============================================================
# 4. Hooks dans settings.json (fusion idempotente)
# ============================================================
Write-Etape 'Hooks Claude Code'
$settings = $null
if (Test-Path $ClaudeSettingsPath) {
    try { $settings = Get-Content $ClaudeSettingsPath -Raw -Encoding UTF8 | ConvertFrom-Json }
    catch {
        Write-Host "ERREUR : settings.json illisible ($ClaudeSettingsPath) : $($_.Exception.Message)" -ForegroundColor Red
        Write-Host 'Corrige-le ou renomme-le, puis relance. Rien n''a été modifié.'
        exit 1
    }
} else {
    $settings = [pscustomobject]@{}
}
if (-not $settings.hooks) {
    $settings | Add-Member -NotePropertyName 'hooks' -NotePropertyValue ([pscustomobject]@{})
}

function New-HookCommand([string]$scriptName, [string[]]$extraArgs) {
    $scriptPath = Join-Path $PSScriptRoot $scriptName
    $cmd = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$scriptPath`" -VaultPath `"$VaultPath`""
    $extraArgs = @($extraArgs | Where-Object { $_ })
    if ($extraArgs.Count -gt 0) { $cmd += ' ' + ($extraArgs -join ' ') }
    return $cmd
}

$extraByEvent = @{
    'SessionStart'     = @($(if ($SyncClaudeMd) { '-SyncClaudeMd' }))
    'UserPromptSubmit' = @()
    'Stop'             = @($(if ($EnableAutoCommit) { '-AutoCommit' }),
                           $(if ($EnablePush) { '-Push' }))
}

# Retirer d'abord toutes les entrées du kit, actuelles ou anciennes (relancer
# l'installation ne duplique rien ; l'ancien hook SessionEnd disparaît), en
# gardant tout le reste tel quel.
$remplaces = Remove-KitEntries $settings
if ($remplaces -gt 0) { Write-Ok "$remplaces entrée(s) du kit déjà présente(s), remplacée(s)" }

foreach ($eventName in $HOOK_EVENTS) {
    $scriptName = $HOOK_SCRIPTS[$eventName]
    $command = New-HookCommand $scriptName $extraByEvent[$eventName]
    $newEntry = [pscustomobject]@{
        hooks = @([pscustomobject]@{ type = 'command'; command = $command })
    }
    $all = @(@($settings.hooks.$eventName) | Where-Object { $null -ne $_ }) + $newEntry
    if ($settings.hooks.PSObject.Properties.Name -contains $eventName) {
        $settings.hooks.$eventName = $all
    } else {
        $settings.hooks | Add-Member -NotePropertyName $eventName -NotePropertyValue $all
    }
    Write-Ok "$eventName -> $scriptName"
}

if ($PSCmdlet.ShouldProcess($ClaudeSettingsPath, 'Écrire les hooks du kit')) {
    if (-not (Test-Path $claudeDir)) { New-Item -ItemType Directory -Path $claudeDir -Force | Out-Null }
    if (Test-Path $ClaudeSettingsPath) {
        $backup = "$ClaudeSettingsPath.bak-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
        Copy-Item $ClaudeSettingsPath $backup
        Write-Ok "Sauvegarde de l'ancien settings.json : $backup"
    }
    [System.IO.File]::WriteAllText($ClaudeSettingsPath,
        ($settings | ConvertTo-Json -Depth 20), [System.Text.UTF8Encoding]::new($false))
    Write-Ok 'settings.json mis à jour'
}

# ============================================================
# 5. Tâche planifiée de consolidation
# ============================================================
if ($SkipScheduledTask) {
    Write-Etape 'Tâche de nuit : sautée (-SkipScheduledTask)'
} else {
    Write-Etape "Tâche planifiée '$TASK_NAME' (quotidienne, $ConsolidationTime)"
    $consolidationScript = Join-Path $PSScriptRoot 'consolidation-nightly.ps1'
    # powershell.exe (5.1, présent sur tout Windows, celui des hooks) plutôt
    # que pwsh.exe : installé depuis le Microsoft Store, pwsh n'est qu'un alias
    # d'exécution (WindowsApps) que le Planificateur ne sait pas lancer la nuit
    # (0x80070002). -WindowStyle Hidden : la tâche tourne dans la session de
    # l'utilisateur ; sans lui, un rattrapage le matin ouvre une console
    # plusieurs minutes, et la fermer arrête la consolidation.
    $exe = 'powershell.exe'
    $action = New-ScheduledTaskAction -Execute $exe `
        -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$consolidationScript`" -VaultPath `"$VaultPath`" -Provider $Provider"
    $trigger = New-ScheduledTaskTrigger -Daily -At $ConsolidationTime
    # Rattrapage si le PC était éteint, pas de réveil forcé, 2 relances,
    # limite large : un modèle local lent dépasse facilement 10 minutes.
    $taskSettings = New-ScheduledTaskSettingsSet `
        -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
        -RestartCount 2 -RestartInterval (New-TimeSpan -Minutes 30) `
        -ExecutionTimeLimit (New-TimeSpan -Minutes 60)
    $principal = New-ScheduledTaskPrincipal `
        -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
    if ($PSCmdlet.ShouldProcess($TASK_NAME, "Créer/recréer la tâche quotidienne à $ConsolidationTime")) {
        try {
            Register-ScheduledTask -TaskName $TASK_NAME -Trigger $trigger -Action $action `
                -Settings $taskSettings -Principal $principal -Force `
                -Description 'Consolidation de nuit the-brain-of-ia : propose une synthèse des notes récentes dans inbox/_proposed/ (jamais d''écriture directe dans la mémoire durable).' |
                Out-Null
            Write-Ok "Tâche créée (compte $env:USERDOMAIN\$env:USERNAME, sans élévation)"
            $info = Get-ScheduledTaskInfo -TaskName $TASK_NAME -ErrorAction SilentlyContinue
            if ($info) { Write-Ok "Prochain run : $($info.NextRunTime)" }
        } catch {
            Write-Host "ERREUR création de la tâche : $($_.Exception.Message)" -ForegroundColor Red
            Write-Host 'Cause possible : permissions. Relance PowerShell en administrateur, ou crée la tâche à la main dans le Planificateur de tâches.'
            exit 2
        }
    }
}

# ============================================================
# 6. Vérification et suite
# ============================================================
Write-Etape 'Vérification'
if ($WhatIfPreference) {
    Write-Host '   Simulation (-WhatIf) : rien n''a été écrit.'
} else {
    $check = Get-Content $ClaudeSettingsPath -Raw -Encoding UTF8 | ConvertFrom-Json
    foreach ($eventName in $HOOK_EVENTS) {
        $kitScript = Join-Path $PSScriptRoot $HOOK_SCRIPTS[$eventName]
        $present = @($check.hooks.$eventName | ForEach-Object { $_.hooks } |
                     Where-Object { Test-KitCommand $_.command $kitScript }).Count -ge 1
        if ($present) { Write-Ok "Hook $eventName présent dans settings.json" }
        else { Write-Warn "Hook $eventName INTROUVABLE dans settings.json après écriture" }
    }
}

Write-Host @"

Installation terminée. La suite, dans l'ordre :
  1. Ouvre une nouvelle session Claude Code : le rapport d'état du vault
     doit apparaître au démarrage (hook SessionStart).
  2. Dis par exemple : « retiens que je préfère les comptes rendus en puces »
     (exemple fictif) — le mémo doit s'écrire dans inbox/memos-auto.md.
  3. Ferme, rouvre une session, demande ce que tu avais demandé de retenir :
     la réponse doit venir du mémo, avec sa source.
  4. Santé du vault à tout moment :
       powershell -NoProfile -ExecutionPolicy Bypass -File .\vault-doctor.ps1
  5. Consolidation à la main, sans rien envoyer ni écrire :
       powershell -NoProfile -ExecutionPolicy Bypass -File .\consolidation-nightly.ps1 -DryRun
  6. Pour tout retirer : .\install.ps1 -Uninstall (le vault reste intact).
"@
