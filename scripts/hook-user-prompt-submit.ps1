<#
.SYNOPSIS
    Hook UserPromptSubmit (Claude Code) : le « retiens… » qui écrit tout seul,
    plus un routage optionnel par mots-clés que TU configures.

.DESCRIPTION
    Version générique du kit the-brain-of-ia. Deux mécanismes, aucun projet
    codé en dur :

    1. Auto-mémo « retiens… » (toujours actif)
       Quand le prompt contient un verbe de persistance explicite
       (« retiens que… », « souviens-toi de… », « n'oublie pas que… »,
       « garde en mémoire : … », « enregistre que… »), le fait énoncé est
       écrit immédiatement dans inbox/memos-auto.md du vault, en tête de
       liste (récent en haut), sans dépendre de la bonne volonté du modèle.
       Le hook SessionStart réinjecte ces mémos à la session suivante :
       c'est la boucle complète « dit une fois, retrouvé ensuite », sans
       moteur d'indexation. Le mémo reste un candidat dans inbox/ :
       à toi de le promouvoir en note durable, ou de le supprimer.
       Garde-fous : négation (« ne retiens pas… ») ignorée, doublon exact
       ignoré, texte ressemblant à un secret refusé (jamais de clé dans
       le vault).

    2. Routage par mots-clés (optionnel, configuré par toi)
       Si CERVEAU/routage-mots-cles.json existe dans le vault, chaque entrée
       peut associer des mots-clés à un skill à charger et/ou à un projet
       dont l'index et les deux derniers journaux sont injectés (tronqués).
       Exemple FICTIF de configuration :
         [
           { "mots": ["atelier", "menuiserie"],
             "skill": "exemple-atelier",
             "projet": "atelier-exemple" },
           { "mots": ["comptabilité"], "skill": "exemple-compta" }
         ]
       Un « mode méta » (audit, synthèse, « explique comment marche… »)
       désactive le routage : parler DES projets ne doit pas charger
       leur contexte. L'auto-mémo, lui, reste actif dans tous les cas.

    Le dossier CERVEAU/cerveau-prive/ n'est jamais lu par ce script.

.PARAMETER VaultPath
    Racine du vault. Par défaut : $env:CERVEAU_VAULT, sinon le dossier
    « vault » voisin du dossier scripts/ du kit, sinon le dossier parent
    de ce script. install.ps1 passe toujours ce paramètre explicitement.

.PARAMETER MemoPath
    Fichier des mémos auto-sauvés. Défaut : <vault>\inbox\memos-auto.md.

.PARAMETER RoutingConfigPath
    Fichier de routage par mots-clés. Défaut :
    <vault>\CERVEAU\routage-mots-cles.json (absent = routage désactivé).

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File .\hook-user-prompt-submit.ps1 -VaultPath <chemin-du-vault>

.NOTES
    Entrée : JSON Claude Code sur stdin (champ « prompt »).
    Sortie : JSON { hookSpecificOutput: { hookEventName, additionalContext } }
    ou « {} » si rien à signaler. Toujours exit 0.
    Éprouvé sous Windows (PowerShell 5.1) dans de vraies sessions Claude Code.
#>
[CmdletBinding()]
param(
    [string]$VaultPath = $env:CERVEAU_VAULT,
    [string]$MemoPath,
    [string]$RoutingConfigPath
)

$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$ErrorActionPreference = 'SilentlyContinue'

if (-not $VaultPath) {
    $kitVault = Join-Path (Split-Path $PSScriptRoot -Parent) 'vault'
    if (Test-Path (Join-Path $kitVault 'CERVEAU.md')) { $VaultPath = $kitVault }
    else { $VaultPath = Split-Path $PSScriptRoot -Parent }
}
if (-not $MemoPath) { $MemoPath = Join-Path $VaultPath 'inbox\memos-auto.md' }
if (-not $RoutingConfigPath) { $RoutingConfigPath = Join-Path $VaultPath 'CERVEAU\routage-mots-cles.json' }

# --- Lecture du prompt --------------------------------------------------------
# Lecture directe du flux, en UTF-8 : sous PowerShell 5.1, « $input » est
# refusé dans un script [CmdletBinding()] (InputObjectNotBound) et, sans lui,
# décode le JSON de Claude Code en page de code OEM (accents cassés).
[Console]::InputEncoding = [System.Text.UTF8Encoding]::new($false)
$inputJson = [Console]::In.ReadToEnd()
$prompt = ''
try { $prompt = ($inputJson | ConvertFrom-Json).prompt } catch { $prompt = $env:CLAUDE_USER_PROMPT }
if (-not $prompt) { Write-Output '{}'; exit 0 }
$promptLower = $prompt.ToLower()

$msgParts = @()

# ============================================================
# 1. Auto-mémo « retiens… »
# ============================================================
$memoSaved = $false
$memoRefused = $false
$memoText = ''
$memoVerb = ''

# Négation explicite : « ne retiens pas », « n'enregistre pas »… on ne capture rien.
$negation = $promptLower -match "(?i)\b(ne|n')\s*(retiens|souviens|enregistre|garde)\b[^.\r\n]{0,20}\bpas\b"

if (-not $negation) {
    # Le groupe capturant s'arrête avant fin de ligne / guillemet pour ne pas
    # avaler la ponctuation de fin de phrase ou du JSON d'entrée.
    $retiensPatterns = @(
        '(?i)\bretiens\b\s*(?:ce\s+mot|cette\s+info|ce\s+truc|ce\s+fait|que|ceci|cela|ça|:)\s*:?\s*([^\r\n"]{2,250})',
        '(?i)\bsouviens.?toi\b\s*(?:de\s+|que\s+|:)\s*([^\r\n"]{2,250})',
        '(?i)\bn.?oublie\s+pas\b\s*(?:de\s+|que\s+|:)\s*([^\r\n"]{2,250})',
        '(?i)\bgarde\s+en\s+m[eé]moire\s*:?\s*([^\r\n"]{2,250})',
        '(?i)\benregistre\s+(?:que\s+|ceci\s*:|:)\s*([^\r\n"]{2,250})'
    )
    foreach ($pat in $retiensPatterns) {
        if ($prompt -match $pat) {
            $captured = $Matches[1].Trim().TrimEnd('.', '!', '?', ',', ';', ':', '"', "'", '`')
            if ($captured.Length -ge 2 -and $captured.Length -le 250) {
                $memoText = $captured
                if     ($pat -match 'retiens')  { $memoVerb = 'retiens' }
                elseif ($pat -match 'souviens') { $memoVerb = 'souviens-toi' }
                elseif ($pat -match 'oublie')   { $memoVerb = "n'oublie pas" }
                elseif ($pat -match 'moire')    { $memoVerb = 'garde en mémoire' }
                else                            { $memoVerb = 'enregistre' }
                break
            }
        }
    }
}

# Garde-fou secret : un mémo n'est jamais l'endroit pour une clé ou un mot de passe.
$ressembleSecret = $memoText -match '(?i)(sk-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16}|-----BEGIN|mot de passe\s*(est|:|=)|api[_-]?key\s*[:=])'

if ($memoText -and $ressembleSecret) {
    $memoRefused = $true
} elseif ($memoText) {
    try {
        $memoDir = Split-Path $MemoPath -Parent
        if (-not (Test-Path $memoDir)) { New-Item -ItemType Directory -Path $memoDir -Force | Out-Null }

        $timestamp = Get-Date -Format 'yyyy-MM-dd HH:mm'
        $memoLine = "- **$timestamp** ($memoVerb) : $memoText"
        $sectionHeader = '## Mémos auto-sauvés (hook UserPromptSubmit)'
        $sectionIntro  = '> Déclenchés par « retiens / souviens-toi / n''oublie pas / garde en mémoire / enregistre ». Récent en haut. Candidats : à promouvoir en note durable ou à supprimer.'
        $utf8NoBom = [System.Text.UTF8Encoding]::new($false)

        $content = ''
        if (Test-Path $MemoPath) { $content = [System.IO.File]::ReadAllText($MemoPath, $utf8NoBom) }

        # Doublon exact (même texte déjà mémorisé) : ne pas réécrire.
        if ($content -match [regex]::Escape(": $memoText")) {
            $memoSaved = $true
        } else {
            if (-not $content) {
                $content = "---`ntitle: Mémos auto-sauvés`ntags: [memo, auto-sauve, candidat]`ntype: inbox`nstatus: ready`n---`n`n# Mémos auto-sauvés`n`n$sectionHeader`n`n$sectionIntro`n"
            }
            if (-not $content.EndsWith("`n")) { $content += "`n" }
            $sectionRegex = "(?ms)($([regex]::Escape($sectionHeader))\r?\n\r?\n$([regex]::Escape($sectionIntro))\r?\n)"
            if ($content -match $sectionRegex) {
                $content = [regex]::Replace($content, $sectionRegex, "`${1}`n$memoLine`n")
            } else {
                $content = $content.TrimEnd() + "`n`n$sectionHeader`n`n$sectionIntro`n`n$memoLine`n"
            }
            [System.IO.File]::WriteAllText($MemoPath, $content, $utf8NoBom)
            $memoSaved = $true
        }
    } catch { $memoSaved = $false }
}

if ($memoRefused) {
    $msgParts += @"
[AUTO-MÉMO REFUSÉ - hook UserPromptSubmit]
Le texte à retenir ressemble à un secret (clé, mot de passe…). Rien n'a été écrit dans le vault : les secrets vivent hors du vault et hors de git.
"@
} elseif ($memoSaved) {
    $msgParts += @"
[AUTO-MÉMO SAUVÉ - hook UserPromptSubmit]
Verbe de persistance détecté ('$memoVerb'). Mémo écrit automatiquement dans inbox/memos-auto.md :
> $memoText

Il sera réinjecté au démarrage des prochaines sessions. Si l'information est structurante (règle, décision), propose aussi une note durable en candidat dans inbox/ — sans double-écriture si c'est redondant.
"@
}

# ============================================================
# 2. Routage par mots-clés (configuration de l'utilisateur)
# ============================================================
# Mode méta : parler DES projets (audit, synthèse…) ne charge pas leur contexte.
$metaKeywords = @(
    'audit', 'auditer', 'rapport', 'synthèse', 'syntheses', 'synthèse',
    'consolide', 'consolider', 'analyse complète', 'analyser',
    'liste les', 'lister les', 'discussion sur', 'parle de', 'parler de',
    'à propos de', 'a propos de', 'concernant', 'mode meta', '[meta]',
    'sans toucher', 'sans modifier', "pas d'action", 'juste pour info',
    'explique', 'explique-moi', 'décris', 'comment marche'
)
$metaHits = 0
foreach ($mk in ($metaKeywords | Select-Object -Unique)) {
    if ($promptLower.Contains($mk)) { $metaHits++; if ($metaHits -ge 2) { break } }
}
$isMetaMode = ($metaHits -ge 2) -or ($metaHits -ge 1 -and $prompt.Length -gt 250)

if (-not $isMetaMode -and (Test-Path $RoutingConfigPath)) {
    try {
        $routes = Get-Content $RoutingConfigPath -Raw -Encoding UTF8 | ConvertFrom-Json
        foreach ($route in @($routes)) {
            $motTrouve = $null
            foreach ($mot in @($route.mots)) {
                if ($mot -and $promptLower.Contains(([string]$mot).ToLower())) { $motTrouve = $mot; break }
            }
            if (-not $motTrouve) { continue }

            if ($route.skill) {
                $msgParts += @"
[ROUTAGE MOTS-CLÉS - hook UserPromptSubmit]
Le prompt contient « $motTrouve ». Charge le skill '$($route.skill)' avant toute action significative sur ce sujet.
"@
            }

            # Projet : slug strict (pas de traversée de chemin), index tronqué
            # à 60 lignes + 2 derniers journaux tronqués à 40 lignes.
            if ($route.projet -and ([string]$route.projet) -match '^[A-Za-z0-9][A-Za-z0-9_-]*$') {
                $projDir = Join-Path $VaultPath "projects\$($route.projet)"
                $projectContent = @()
                $indexPath = Join-Path $projDir 'index.md'
                if (Test-Path $indexPath) {
                    $idxLines = Get-Content $indexPath -Encoding UTF8 -TotalCount 60 -ErrorAction SilentlyContinue
                    if ($idxLines) {
                        $projectContent += "### projects/$($route.projet)/index.md (auto-chargé, 60 premières lignes)`n`n" + ($idxLines -join "`n")
                    }
                }
                $logsDir = Join-Path $projDir 'logs'
                if (Test-Path $logsDir) {
                    $recentLogs = Get-ChildItem -Path $logsDir -Filter '*.md' -ErrorAction SilentlyContinue |
                                  Sort-Object LastWriteTime -Descending | Select-Object -First 2
                    foreach ($log in $recentLogs) {
                        $logLines = Get-Content $log.FullName -Encoding UTF8 -TotalCount 40 -ErrorAction SilentlyContinue
                        if ($logLines) {
                            $projectContent += "### projects/$($route.projet)/logs/$($log.Name) (auto-chargé, 40 premières lignes)`n`n" + ($logLines -join "`n")
                        }
                    }
                }
                if ($projectContent.Count -gt 0) {
                    $msgParts += "[CONTEXTE PROJET AUTO-CHARGÉ - $($route.projet)]`nIndex + derniers journaux ci-dessous, déjà dans ton contexte : pas besoin de les relire.`n`n" +
                                 ($projectContent -join "`n`n---`n`n")
                }
            }
        }
    } catch {
        $msgParts += "[ROUTAGE MOTS-CLÉS] Configuration illisible ($RoutingConfigPath) : $($_.Exception.Message)"
    }
}

# --- Sortie -------------------------------------------------------------------
if ($msgParts.Count -eq 0) { Write-Output '{}'; exit 0 }

$output = @{
    hookSpecificOutput = @{
        hookEventName     = 'UserPromptSubmit'
        additionalContext = ($msgParts -join "`n`n")
    }
} | ConvertTo-Json -Depth 4 -Compress

Write-Output $output
exit 0
