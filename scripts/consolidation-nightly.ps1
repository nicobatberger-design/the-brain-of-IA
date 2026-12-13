<#
.SYNOPSIS
    Consolidation de nuit : lit les journaux et l'inbox récents, demande à un
    modèle d'en extraire patterns, décisions et liens manquants, et dépose
    une PROPOSITION dans inbox/_proposed/. Jamais d'écriture directe dans la
    mémoire durable : l'humain relit et promeut.

.DESCRIPTION
    Version générique du kit the-brain-of-ia.

    Fournisseurs de modèle (appel HTTP direct, jamais via l'agent) :
      - ollama    (DÉFAUT) : modèle local, 100 % hors ligne, aucun envoi.
                    C'est le défaut parce que tes notes sont privées :
                    rien ne quitte la machine sans choix explicite.
      - gemini    : API cloud. N'utiliser qu'en connaissance de cause :
                    le contenu des notes collectées est ENVOYÉ au fournisseur.
                    Clé lue dans $env:GEMINI_API_KEY (ou GOOGLE_API_KEY).
      - anthropic : API cloud payante, même avertissement d'envoi.
                    Clé lue dans $env:ANTHROPIC_API_KEY.
    Aucune clé n'est lue depuis un fichier du vault, aucune n'est journalisée.
    En cas d'échec du fournisseur demandé, le script s'arrête avec un code
    non nul plutôt que de basculer en silence vers un autre envoi cloud.
    Seule bascule automatique : -Provider gemini sans clé -> ollama local,
    annoncée dans le journal.

    Anti-redite : CERVEAU/consolidation-ledger.json mémorise les patterns
    déjà signalés (pending/done/rejected/snoozed). Le modèle doit réutiliser
    les identifiants existants ; le script met le registre à jour après coup.
    Tu peux marquer un pattern « rejected » ou « done » à la main dans ce
    fichier pour qu'il ne soit plus re-signalé.

    Vérification avant écriture (déterministe, sans modèle) : chaque
    [[lien]] cité dont la cible n'existe pas est marqué « note introuvable »,
    chaque note candidate déjà existante est marquée « existe déjà ».
    Une réponse sans vraie synthèse (« # Consolidation » + sections) est
    écartée : un code de retour 0 ne prouve rien.

    CERVEAU/cerveau-prive/ n'est jamais lu, quel que soit le fournisseur.

.PARAMETER VaultPath
    Racine du vault. Par défaut : $env:CERVEAU_VAULT, sinon le dossier
    « vault » voisin du dossier scripts/ du kit, sinon le dossier parent
    de ce script.

.PARAMETER Provider
    ollama (défaut, local), gemini ou anthropic (cloud, envoi explicite).

.PARAMETER LookbackDays
    Fenêtre de collecte en jours. Défaut : 7.

.PARAMETER DryRun
    N'appelle aucun modèle, n'écrit rien : affiche les statistiques de
    collecte et le prompt système. Le contenu des notes n'est affiché
    qu'avec -ShowContent (évite de déverser le vault dans un terminal
    ou un journal partagé par accident).

.PARAMETER ShowContent
    Avec -DryRun, affiche aussi le début du contenu collecté.

.PARAMETER OllamaModel / GeminiModel / AnthropicModel
    Noms de modèles, à adapter à ce que ton fournisseur sert réellement.
    Défauts prudents, à vérifier : les catalogues changent vite.

.PARAMETER OllamaUrl
    Défaut : http://localhost:11434/api/generate

.PARAMETER SortieTest
    Essai sans effet de bord : la synthèse est écrite dans ce fichier,
    rien dans inbox/_proposed/, registre inchangé.

.PARAMETER LogDir
    Journal du job. Défaut : $env:CERVEAU_LOG_DIR, sinon
    %LOCALAPPDATA%\the-brain-of-ia\logs (hors vault, hors git).

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File .\consolidation-nightly.ps1 -DryRun
    powershell -NoProfile -ExecutionPolicy Bypass -File .\consolidation-nightly.ps1
    powershell -NoProfile -ExecutionPolicy Bypass -File .\consolidation-nightly.ps1 -Provider gemini

.NOTES
    Codes de retour : 0 = OK ou rien à consolider, 1 = configuration/clé,
    3 = tous les appels modèle ont échoué.
    Éprouvé sous Windows (PowerShell 5.1) : -DryRun, et consolidation
    complète avec Ollama qwen2.5:7b sur un vault de notes fictives (cerveau
    privé jamais lu, registre repris au passage suivant). Lancement réel par
    le Planificateur de tâches éprouvé le 13/12/2026 (powershell.exe, code 0,
    environ 4 min 30). La réponse du modèle est remise au format (synthèse
    répétée, texte ajouté, registre mal formé, faux pattern « aucun ») ; les
    dates du frontmatter sont posées par le script.
#>
[CmdletBinding()]
param(
    [string]$VaultPath = $env:CERVEAU_VAULT,
    [ValidateSet('ollama', 'gemini', 'anthropic')]
    [string]$Provider = 'ollama',
    [int]$LookbackDays = 7,
    [switch]$DryRun,
    [switch]$ShowContent,
    [string]$OllamaModel = 'qwen2.5:7b',
    [string]$OllamaUrl = 'http://localhost:11434/api/generate',
    [string]$GeminiModel = 'gemini-2.5-flash',
    [string]$AnthropicModel = 'claude-sonnet-4-5',
    [string]$SortieTest = '',
    [string]$LogDir = $env:CERVEAU_LOG_DIR
)

$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$ErrorActionPreference = 'Stop'

if (-not $VaultPath) {
    $kitVault = Join-Path (Split-Path $PSScriptRoot -Parent) 'vault'
    if (Test-Path (Join-Path $kitVault 'CERVEAU.md')) { $VaultPath = $kitVault }
    else { $VaultPath = Split-Path $PSScriptRoot -Parent }
}
if (-not (Test-Path $VaultPath)) { Write-Host "ERREUR : vault introuvable : $VaultPath"; exit 1 }
if (-not $LogDir) {
    $base = if ($env:LOCALAPPDATA) { $env:LOCALAPPDATA } else { $env:TEMP }
    $LogDir = Join-Path $base 'the-brain-of-ia\logs'
}
if (-not (Test-Path $LogDir)) { New-Item -ItemType Directory -Path $LogDir -Force | Out-Null }

$LOG = Join-Path $LogDir 'consolidation.log'
$PROPOSED_DIR = Join-Path $VaultPath 'inbox\_proposed'
$DATE = Get-Date -Format 'yyyy-MM-dd'
$MAX_TOKENS = 4000
# Un modèle local lit peu et lentement : budget réduit, réponse bornée.
$OLLAMA_CTX = 16384
$OLLAMA_MAX_CHARS = 26000
$OLLAMA_MAX_OUT = 2000
$MODEL = switch ($Provider) { 'gemini' { $GeminiModel } 'anthropic' { $AnthropicModel } default { $OllamaModel } }

function Write-ConsolidationLog([string]$line) {
    $ts = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
    Add-Content -Path $LOG -Value "[$ts] $line" -Encoding UTF8
    Write-Host "[$ts] $line"
}

# ============================================================
# 1. Clés (variables d'environnement uniquement)
# ============================================================
$geminiKey = $null; $anthropicKey = $null
if ($DryRun) {
    Write-ConsolidationLog 'Mode DRY-RUN : aucun appel modèle, aucune écriture.'
} else {
    $geminiKey = $env:GEMINI_API_KEY
    if (-not $geminiKey) { $geminiKey = [Environment]::GetEnvironmentVariable('GEMINI_API_KEY', 'User') }
    if (-not $geminiKey) { $geminiKey = $env:GOOGLE_API_KEY }
    $anthropicKey = $env:ANTHROPIC_API_KEY
    if (-not $anthropicKey) { $anthropicKey = [Environment]::GetEnvironmentVariable('ANTHROPIC_API_KEY', 'User') }

    if ($Provider -eq 'gemini' -and -not $geminiKey) {
        Write-ConsolidationLog 'WARN : clé Gemini absente (GEMINI_API_KEY) -> bascule sur Ollama local.'
        $Provider = 'ollama'; $MODEL = $OllamaModel
    }
    if ($Provider -eq 'anthropic' -and -not $anthropicKey) {
        Write-ConsolidationLog "ABORT : -Provider anthropic mais ANTHROPIC_API_KEY absente. Utilise -Provider ollama (local) ou définis la clé dans l'environnement, jamais dans le vault."
        exit 1
    }
    if ($Provider -ne 'ollama') {
        Write-ConsolidationLog "ATTENTION : fournisseur cloud '$Provider' ($MODEL) — le contenu des notes collectées va lui être envoyé."
    }
}

# ============================================================
# 2. Collecte : logs/ + projects/*/logs/ + inbox/ récents
#    (jamais cerveau-prive/, jamais inbox/_proposed/)
# ============================================================
$cutoff = (Get-Date).AddDays(-$LookbackDays)
Write-ConsolidationLog "Collecte des notes modifiées depuis $($cutoff.ToString('yyyy-MM-dd HH:mm'))..."

$logFiles = @(Get-ChildItem -Path (Join-Path $VaultPath 'logs') -Filter '*.md' -File -ErrorAction SilentlyContinue |
              Where-Object { $_.LastWriteTime -ge $cutoff })
foreach ($proj in @(Get-ChildItem -Path (Join-Path $VaultPath 'projects') -Directory -ErrorAction SilentlyContinue)) {
    $logFiles += @(Get-ChildItem -Path (Join-Path $proj.FullName 'logs') -Filter '*.md' -File -ErrorAction SilentlyContinue |
                   Where-Object { $_.LastWriteTime -ge $cutoff })
}
$inboxFiles = @(Get-ChildItem -Path (Join-Path $VaultPath 'inbox') -Filter '*.md' -File -ErrorAction SilentlyContinue |
                Where-Object { $_.LastWriteTime -ge $cutoff -and $_.Name -ne 'README.md' })
$allFiles = @($logFiles + $inboxFiles | Sort-Object LastWriteTime -Descending)
Write-ConsolidationLog "Collectées : $($logFiles.Count) journaux + $($inboxFiles.Count) inbox = $($allFiles.Count) fichiers"

if ($allFiles.Count -eq 0) {
    Write-ConsolidationLog 'RIEN À CONSOLIDER : aucune note modifiée dans la fenêtre. Exit 0.'
    exit 0
}

$MAX_SIZE = 200000        # budget global du prompt (~50 000 jetons)
$MAX_PER_FILE = 15000     # un fichier énorme ne peut pas tout manger
$totalSize = 0; $includedCount = 0; $skippedCount = 0
$contentBuilder = New-Object System.Text.StringBuilder
foreach ($f in $allFiles) {
    $content = Get-Content $f.FullName -Raw -Encoding UTF8 -ErrorAction SilentlyContinue
    if (-not $content) { continue }
    if ($content -match '-----BEGIN (RSA |EC |OPENSSH |PGP )?PRIVATE KEY-----') {
        Write-ConsolidationLog "WARN : fichier écarté (ressemble à une clé privée) : $($f.Name)"
        $skippedCount++; continue
    }
    if ($content.Length -gt $MAX_PER_FILE) {
        $content = $content.Substring(0, $MAX_PER_FILE) + "`n`n[... TRONQUÉ : fichier original $($content.Length) caractères ...]"
    }
    $relPath = $f.FullName.Replace("$VaultPath\", '').Replace('\', '/')
    $section = "`n`n---`n## $relPath`n_(modifié : $($f.LastWriteTime.ToString('yyyy-MM-dd HH:mm')))_`n`n$content"
    if ($totalSize + $section.Length -gt $MAX_SIZE) { $skippedCount++; continue }
    [void]$contentBuilder.Append($section)
    $totalSize += $section.Length; $includedCount++
}
$collectedContent = $contentBuilder.ToString()
Write-ConsolidationLog "Prompt construit : $includedCount/$($allFiles.Count) fichiers inclus ($totalSize caractères), $skippedCount écarté(s)"

# ============================================================
# 2bis. Registre anti-redite
# ============================================================
$LEDGER = Join-Path $VaultPath 'CERVEAU\consolidation-ledger.json'
$ledgerObj = $null
$knownPatternsBlock = '(aucun pattern antérieur enregistré)'
if (Test-Path $LEDGER) {
    try {
        $ledgerObj = Get-Content $LEDGER -Raw -Encoding UTF8 | ConvertFrom-Json
        $lines = @()
        $cutoffSnooze = (Get-Date).AddDays(-14)
        foreach ($p in @($ledgerObj.patterns)) {
            $tag = switch ($p.status) {
                'done'     { '[RÉSOLU - NE PAS re-signaler]' }
                'rejected' { '[REJETÉ par l''humain - NE PAS re-signaler]' }
                'snoozed'  { '[EN VEILLE - NE PAS re-signaler]' }
                default {
                    $last = [datetime]::Parse($p.last_seen)
                    if ($last -gt $cutoffSnooze) { '[DÉJÀ SIGNALÉ récemment - ne re-signaler QUE si évolution notable]' }
                    else { '[EN ATTENTE ancien (> 14 j) - peut être re-signalé si toujours d''actualité]' }
                }
            }
            $lines += "- ($($p.id)) $($p.desc) $tag"
        }
        if ($lines.Count -gt 0) { $knownPatternsBlock = $lines -join "`n" }
        Write-ConsolidationLog "Registre chargé : $(@($ledgerObj.patterns).Count) patterns connus."
    } catch {
        Write-ConsolidationLog "WARN : registre illisible ($($_.Exception.Message)), consolidation sans anti-redite."
        $ledgerObj = $null
    }
} else {
    $ledgerObj = [pscustomobject]@{ updated = $DATE; patterns = @() }
}

# ============================================================
# 3. Prompt
# ============================================================
$systemPrompt = @"
Tu es un assistant de consolidation mémoire pour un vault personnel en fichiers Markdown.
logs/ = journal brut des sessions, inbox/ = capture rapide et candidats, permanent/ = savoir consolidé (une idée par note, reliée par des [[wikilinks]]), projects/ = un dossier par projet.

Ta mission : lire les notes ci-dessous, identifier ce qui mérite consolidation, et proposer UN seul fichier de consolidation. Tu proposes, l'humain décide : n'écris jamais comme si c'était déjà intégré à la mémoire durable.

=== ANTI-REDITE (IMPORTANT) ===
Les patterns suivants ont DÉJÀ été signalés lors de consolidations précédentes. Respecte leur statut :
$knownPatternsBlock

Ne re-signale PAS un pattern marqué [RÉSOLU], [REJETÉ] ou [EN VEILLE]. Ne re-signale un pattern [DÉJÀ SIGNALÉ récemment] QUE s'il a notablement évolué. Un pattern reformulé avec d'autres mots reste un DOUBLON : réutilise son identifiant exact, n'invente jamais un nouveau slug pour un sujet déjà présent. Concentre-toi sur ce qui est NOUVEAU. Si tout est déjà couvert, dis-le franchement.

=== FORMAT DE SORTIE OBLIGATOIRE ===
Ta réponse doit être EXACTEMENT le contenu du fichier .md, commençant par '---' EN PREMIÈRE LIGNE (frontmatter YAML), sans bloc de code autour. Structure :

---
title: Consolidation auto YYYY-MM-DD
tags: [consolidation, auto-genere, review-needed]
created: YYYY-MM-DD
updated: YYYY-MM-DD
status: ready
type: inbox
review_after: YYYY-MM-DD (date + 30 jours)
---

# Consolidation YYYY-MM-DD

> Proposé par le job de nuit. À relire : intégrer manuellement ce qui est pertinent dans permanent/ ou projects/, puis supprimer ce fichier.

## Patterns récurrents détectés (max 3)
- ... (NOUVEAUX uniquement, cf. anti-redite)

## Décisions implicites ou non documentées (max 3)
- ...

## Liens manquants entre notes/projets (max 5)
- [[note A]] et [[note B]] traitent du même sujet sans wikilink

## Notes candidates à créer dans permanent/ (max 2)
1. **titre-propose-kebab-case** : un paragraphe de présentation

Puis, APRÈS le contenu markdown, ajoute un bloc de mise à jour du registre (il sera retiré du fichier final). Format EXACT :

<!-- LEDGER-UPDATE
{"patterns":[{"id":"slug-court-kebab","desc":"description courte du pattern signalé cette nuit","status":"pending"}]}
-->

Une entrée par pattern signalé, en réutilisant l'id existant le cas échéant. Aucun nouveau pattern : {"patterns":[]}.

RÈGLES STRICTES :
- Ne rien inventer. Aucun pattern nouveau : écrire « Aucun pattern nouveau significatif sur la fenêtre (cf. anti-redite). »
- Ne pas reformuler le contenu existant : identifier ce qui MANQUE comme structure.
- Max 600 mots dans le fichier (hors bloc LEDGER-UPDATE). En français, ton sec et factuel.
"@

$userMessage = "Voici les notes à analyser (fenêtre = $LookbackDays derniers jours, $includedCount fichiers, ~$totalSize caractères) :`n`n$collectedContent"

# ============================================================
# 4. Dry-run
# ============================================================
if ($DryRun) {
    Write-Host ''
    Write-Host '=== PROMPT SYSTÈME ===' -ForegroundColor Cyan
    Write-Host $systemPrompt
    Write-Host ''
    Write-Host "=== CONTENU COLLECTÉ : $includedCount fichiers, $totalSize caractères ===" -ForegroundColor Cyan
    if ($ShowContent) {
        Write-Host $userMessage.Substring(0, [Math]::Min(2000, $userMessage.Length))
        Write-Host '...[tronqué]...' -ForegroundColor DarkGray
    } else {
        Write-Host '(contenu non affiché : ajouter -ShowContent pour le voir)'
    }
    Write-Host ''
    Write-Host 'DRY-RUN OK. Aucun appel modèle. Aucun fichier écrit.' -ForegroundColor Green
    exit 0
}

# ============================================================
# 5. Appel modèle (HTTP direct, clé en en-tête, jamais dans l'URL)
# ============================================================
function Invoke-JsonPost {
    param([string]$Url, [hashtable]$Headers, $Payload, [int]$TimeoutSec)
    $tmp = [System.IO.Path]::GetTempFileName()
    [System.IO.File]::WriteAllText($tmp, ($Payload | ConvertTo-Json -Depth 10 -Compress),
        [System.Text.UTF8Encoding]::new($false))
    try {
        $curlArgs = @('-s', '-X', 'POST', $Url, '-H', 'content-type: application/json',
                      '--data-binary', "@$tmp", '--max-time', "$TimeoutSec")
        foreach ($k in $Headers.Keys) { $curlArgs += @('-H', "${k}: $($Headers[$k])") }
        $raw = & curl.exe @curlArgs 2>&1
        if ($LASTEXITCODE -ne 0) { throw "curl exit=$LASTEXITCODE" }
        return ($raw | ConvertFrom-Json -ErrorAction Stop)
    } finally { Remove-Item $tmp -Force -ErrorAction SilentlyContinue }
}

function Test-Synthese([string]$texte) {
    return ([regex]::IsMatch($texte, '(?m)^# Consolidation\b') -and
            [regex]::IsMatch($texte, '(?m)^## '))
}

$consolidationText = $null
try {
    Write-ConsolidationLog "Appel modèle via '$Provider' ($MODEL)..."
    switch ($Provider) {
        'ollama' {
            # Budget local : consignes + notes les plus récentes seulement,
            # registre réduit aux identifiants, journaux automatiques écartés
            # (ils remplissent le budget sans rien apprendre).
            $systemLocal = $systemPrompt
            if ($ledgerObj -and @($ledgerObj.patterns).Count -gt 0) {
                $ids = (@($ledgerObj.patterns) | ForEach-Object { $_.id }) -join ', '
                $systemLocal = $systemPrompt.Replace($knownPatternsBlock,
                    "Identifiants déjà signalés (NE PAS re-signaler sauf évolution notable ; réutiliser l'id exact) : $ids")
            }
            $budgetUser = [Math]::Max(12000, $OLLAMA_MAX_CHARS - $systemLocal.Length)
            $sections = [regex]::Split($collectedContent, '(?=\r?\n\r?\n---\r?\n## )') |
                        Where-Object { $_ -notmatch '(?m)^## \S*-session-auto\.md' }
            $contenuLocal = -join $sections
            if ($contenuLocal.Length -gt $budgetUser) {
                $contenuLocal = $contenuLocal.Substring(0, $budgetUser) +
                    "`n`n[... notes plus anciennes retirées pour tenir dans le modèle local ...]"
            }
            $userLocal = "Voici les notes à analyser (les plus récentes de la fenêtre de $LookbackDays jours) :`n$contenuLocal`n`n" +
                "RAPPEL : réponds en français, au format exact demandé (frontmatter '---' en première ligne, puis '# Consolidation $DATE' et les sections '## ...'), puis le bloc LEDGER-UPDATE."
            Write-ConsolidationLog "Ollama : prompt réduit à $($systemLocal.Length + $userLocal.Length) caractères."
            $p = Invoke-JsonPost -Url $OllamaUrl -Headers @{} -TimeoutSec 1800 -Payload @{
                model = $OllamaModel; system = $systemLocal; prompt = $userLocal; stream = $false
                options = @{ num_ctx = $OLLAMA_CTX; num_predict = $OLLAMA_MAX_OUT; temperature = 0.4 }
            }
            if (-not $p.response) { throw 'réponse vide (Ollama lancé ? modèle téléchargé ?)' }
            $consolidationText = $p.response
            Write-ConsolidationLog "Ollama OK (local). Jetons entrée/sortie = $($p.prompt_eval_count)/$($p.eval_count)."
        }
        'gemini' {
            $url = "https://generativelanguage.googleapis.com/v1beta/models/${GeminiModel}:generateContent"
            $p = Invoke-JsonPost -Url $url -Headers @{ 'x-goog-api-key' = $geminiKey } -TimeoutSec 180 -Payload @{
                contents = @(@{ parts = @(@{ text = ($systemPrompt + "`n`n---`n`n" + $userMessage) }) })
                generationConfig = @{ maxOutputTokens = $MAX_TOKENS; temperature = 0.4 }
            }
            if ($p.error) { throw "$($p.error.status) - $($p.error.message)" }
            $consolidationText = ($p.candidates[0].content.parts | ForEach-Object { $_.text }) -join ''
            if (-not $consolidationText) { throw "réponse vide (finishReason=$($p.candidates[0].finishReason))" }
            Write-ConsolidationLog "Gemini OK. Jetons entrée/sortie = $($p.usageMetadata.promptTokenCount)/$($p.usageMetadata.candidatesTokenCount)."
        }
        'anthropic' {
            $p = Invoke-JsonPost -Url 'https://api.anthropic.com/v1/messages' -TimeoutSec 180 `
                -Headers @{ 'x-api-key' = $anthropicKey; 'anthropic-version' = '2023-06-01' } -Payload @{
                model = $AnthropicModel; max_tokens = $MAX_TOKENS; system = $systemPrompt
                messages = @(@{ role = 'user'; content = $userMessage })
            }
            if ($p.type -eq 'error') { throw "$($p.error.type) - $($p.error.message)" }
            $consolidationText = $p.content[0].text
            if (-not $consolidationText) { throw 'réponse vide' }
            Write-ConsolidationLog "Anthropic OK. Jetons entrée/sortie = $($p.usage.input_tokens)/$($p.usage.output_tokens)."
        }
    }
} catch {
    Write-ConsolidationLog "ABORT : appel '$Provider' échoué : $($_.Exception.Message)"
    exit 3
}

# Filet : sans vraie synthèse, rien n'est écrit (brouillon de réflexion,
# réponse tronquée…). On retire seulement ce qui précède le frontmatter.
if (-not (Test-Synthese $consolidationText)) {
    Write-ConsolidationLog "ABORT : pas de synthèse « # Consolidation » avec sections, réponse écartée."
    exit 3
}
$titre = [regex]::Match($consolidationText, '(?m)^# Consolidation\b')
$tirets = [regex]::Matches($consolidationText.Substring(0, $titre.Index), '(?m)^---[ \t]*\r?$')
if ($tirets.Count -ge 2) { $consolidationText = $consolidationText.Substring($tirets[$tirets.Count - 2].Index) }
elseif ($titre.Index -gt 0) { $consolidationText = $consolidationText.Substring($titre.Index) }

if ($SortieTest) {
    [System.IO.File]::WriteAllText($SortieTest, $consolidationText, [System.Text.UTF8Encoding]::new($false))
    Write-ConsolidationLog "ESSAI ($Provider) : synthèse écrite dans $SortieTest ; inbox/_proposed et registre inchangés."
    exit 0
}

# ============================================================
# 5bis. Registre : extraire LEDGER-UPDATE, mettre à jour
# ============================================================
# Lecture tolérante : un petit modèle local met parfois une accolade de trop
# ou un objet JSON par ligne (vu le 13/12/2026 avec qwen2.5:7b, un passage
# sur deux). On lit chaque objet complet du bloc et on réunit leurs patterns.
function Read-LedgerBlock([string]$bloc) {
    $lu = @{ objets = 0; patterns = @() }
    $profondeur = 0; $debut = -1; $dansChaine = $false; $echappe = $false
    for ($c = 0; $c -lt $bloc.Length; $c++) {
        $ch = $bloc[$c]
        if ($dansChaine) {
            if ($echappe) { $echappe = $false }
            elseif ($ch -eq '\') { $echappe = $true }
            elseif ($ch -eq '"') { $dansChaine = $false }
            continue
        }
        if ($ch -eq '"') { if ($profondeur -gt 0) { $dansChaine = $true }; continue }
        if ($ch -eq '{') { if ($profondeur -eq 0) { $debut = $c }; $profondeur++ }
        elseif ($ch -eq '}' -and $profondeur -gt 0) {
            $profondeur--
            if ($profondeur -eq 0) {
                $morceau = $bloc.Substring($debut, $c - $debut + 1) -replace ',\s*([}\]])', '$1'
                try {
                    $objet = $morceau | ConvertFrom-Json -ErrorAction Stop
                    $lu.objets++
                    if ($null -ne $objet.patterns) { $lu.patterns += @($objet.patterns) }
                    elseif ($objet.id) { $lu.patterns += $objet }
                } catch { }
            }
        }
    }
    return $lu
}

$ledgerUpdate = $null
$ledgerMatch = [regex]::Match($consolidationText, '(?s)<!--\s*LEDGER-UPDATE\s*(.*?)\s*-->')
if ($ledgerMatch.Success) {
    $blocLedger = $ledgerMatch.Groups[1].Value.Trim()
    try { $ledgerUpdate = $blocLedger | ConvertFrom-Json -ErrorAction Stop }
    catch {
        $lu = Read-LedgerBlock $blocLedger
        if ($lu.objets -gt 0) {
            $ledgerUpdate = [pscustomobject]@{ patterns = @($lu.patterns) }
            Write-ConsolidationLog "WARN : bloc LEDGER-UPDATE non standard, lu objet par objet ($($lu.objets) objet(s), $(@($lu.patterns).Count) pattern(s))."
        } else {
            $extrait = $blocLedger -replace '\s+', ' '
            Write-ConsolidationLog "WARN : bloc LEDGER-UPDATE illisible, registre inchangé : $($extrait.Substring(0, [Math]::Min(200, $extrait.Length)))"
        }
    }
    $consolidationText = [regex]::Replace($consolidationText, '(?s)<!--\s*LEDGER-UPDATE.*?-->', '').Trim()
}
$consolidationText = $consolidationText.Trim()
if ($consolidationText -match '^```[a-zA-Z]*\s*\r?\n') {
    $consolidationText = [regex]::Replace($consolidationText, '^```[a-zA-Z]*\s*\r?\n', '')
    $consolidationText = [regex]::Replace($consolidationText, '\r?\n```\s*$', '').Trim()
}

# Filet : un petit modèle local se répète parfois (le 13/12/2026, qwen2.5:7b a
# écrit sa synthèse deux fois de suite). On garde la première copie : coupure
# au retour de la première section « ## », ou à un second « # Consolidation ».
$entetes = [regex]::Matches($consolidationText, '(?m)^## [^\r\n]+')
$titresConso = [regex]::Matches($consolidationText, '(?m)^# Consolidation\b')
$coupe = -1
if ($entetes.Count -ge 2) {
    $premiere = $entetes[0].Value.Trim()
    for ($n = 1; $n -lt $entetes.Count; $n++) {
        if ($entetes[$n].Value.Trim() -eq $premiere) { $coupe = $entetes[$n].Index; break }
    }
}
if ($titresConso.Count -ge 2 -and ($coupe -lt 0 -or $titresConso[1].Index -lt $coupe)) { $coupe = $titresConso[1].Index }
if ($coupe -gt 0) {
    $longueurAvant = $consolidationText.Length
    $consolidationText = $consolidationText.Substring(0, $coupe)
    # Restes de la copie : frontmatter recommencé, séparateurs « --- » en fin.
    $consolidationText = [regex]::Replace($consolidationText,
        '\r?\n---[ \t]*\r?\n(?:[A-Za-z_]+:[^\r\n]*\r?\n)+---[ \t]*\s*$', '')
    $consolidationText = [regex]::Replace($consolidationText, '(?:\s*\r?\n---[ \t]*)+\s*$', '').TrimEnd()
    Write-ConsolidationLog "WARN : synthèse répétée par le modèle, copie retirée ($longueurAvant -> $($consolidationText.Length) caractères)."
}

# Ajouts du modèle après la dernière section attendue, derrière un « --- »
# (paragraphe en plus, « ce fichier a été généré… ») : retirés.
$sectionsFinales = [regex]::Matches($consolidationText, '(?m)^## Notes candidates[^\r\n]*')
if ($sectionsFinales.Count -gt 0) {
    $debutFin = $sectionsFinales[$sectionsFinales.Count - 1].Index
    $separateur = [regex]::Match($consolidationText.Substring($debutFin), '(?m)^---[ \t]*\r?$')
    if ($separateur.Success) {
        $consolidationText = $consolidationText.Substring(0, $debutFin + $separateur.Index).TrimEnd()
        Write-ConsolidationLog 'WARN : texte ajouté par le modèle après la dernière section, retiré.'
    }
}

# Dates du frontmatter posées par le script : un modèle calcule mal « date + 30 jours ».
$frontmatter = [regex]::Match($consolidationText, '\A---[ \t]*\r?\n(?:[^\r\n]*\r?\n)*?---[ \t]*(?=\r?\n|\z)')
if ($frontmatter.Success) {
    $revue = (Get-Date).AddDays(30).ToString('yyyy-MM-dd')
    $bloc = [regex]::Replace($frontmatter.Value, '(?m)^(created|updated):[^\r\n]*', "`${1}: $DATE")
    $bloc = [regex]::Replace($bloc, '(?m)^review_after:[^\r\n]*', "review_after: $revue")
    $consolidationText = $bloc + $consolidationText.Substring($frontmatter.Length)
}

if ($ledgerUpdate -and $ledgerObj) {
    $byId = @{}
    foreach ($p in @($ledgerObj.patterns)) { $byId[$p.id] = $p }
    foreach ($u in @($ledgerUpdate.patterns)) {
        if (-not $u.id) { continue }
        # « Aucun pattern » écrit comme un pattern (vu le 13/12/2026) : écarté.
        if ($u.id -match '^(aucun|aucune|none|rien|pas-de)(-|$)') {
            Write-ConsolidationLog "WARN : pseudo-pattern ignoré : $($u.id)"; continue
        }
        if ($u.id -notmatch '^[\p{L}\p{N}][\p{L}\p{N}-]*$') {
            Write-ConsolidationLog "WARN : id de pattern ignoré (pas un slug) : $($u.id)"; continue
        }
        if ($byId.ContainsKey($u.id)) {
            $existing = $byId[$u.id]
            $existing.last_seen = $DATE
            $existing.times_seen = [int]$existing.times_seen + 1
            if ($existing.status -in @('done', 'snoozed')) { $existing.status = 'pending' }
        } else {
            $newP = [pscustomobject]@{
                id = $u.id; desc = $u.desc; first_seen = $DATE; last_seen = $DATE
                times_seen = 1; status = 'pending'; resolution = ''
            }
            $ledgerObj.patterns = @($ledgerObj.patterns) + $newP
            $byId[$u.id] = $newP
        }
    }
    $ledgerObj.updated = $DATE
    try {
        $ledgerDir = Split-Path $LEDGER -Parent
        if (-not (Test-Path $ledgerDir)) { New-Item -ItemType Directory -Path $ledgerDir -Force | Out-Null }
        [System.IO.File]::WriteAllText($LEDGER, ($ledgerObj | ConvertTo-Json -Depth 6),
            [System.Text.UTF8Encoding]::new($false))
        Write-ConsolidationLog "Registre mis à jour : $(@($ledgerObj.patterns).Count) patterns."
    } catch {
        Write-ConsolidationLog "WARN : échec écriture registre ($($_.Exception.Message))."
    }
}

# ============================================================
# 5ter. Vérification déterministe avant écriture
# ============================================================
try {
    $index = @{}
    Get-ChildItem -Path $VaultPath -Recurse -File -Filter '*.md' -ErrorAction SilentlyContinue |
        Where-Object { $_.FullName -notmatch '\\(\.git|node_modules|_archive|cerveau-prive)\\' } |
        ForEach-Object { $index[$_.BaseName.ToLower()] = $_.FullName }
    $introuvables = New-Object System.Collections.Generic.HashSet[string]
    $consolidationText = [regex]::Replace($consolidationText, '\[\[([^\]\|#]+)(?:[#\|][^\]]*)?\]\]', {
        param($m)
        $cible = ($m.Groups[1].Value.Trim() -replace '\.md$', '')
        $nom = (Split-Path $cible -Leaf).ToLower()
        if ($index.ContainsKey($nom) -or (Test-Path (Join-Path $VaultPath $cible))) { return $m.Value }
        [void]$introuvables.Add($cible); return $m.Value + ' (⚠ note introuvable)'
    })
    $script:dejaLa = 0
    $consolidationText = [regex]::Replace($consolidationText, '(?m)^(\d+\.\s+\*\*)([a-z0-9][a-z0-9\-_]+)(\*\*)', {
        param($m)
        $slug = $m.Groups[2].Value.ToLower()
        if ($index.ContainsKey($slug)) {
            $script:dejaLa++
            return $m.Value + " (⚠ existe déjà : $(Split-Path (Split-Path $index[$slug] -Parent) -Leaf)/$slug.md)"
        }
        return $m.Value
    })
    Write-ConsolidationLog "Vérification avant écriture : $($introuvables.Count) lien(s) introuvable(s), $script:dejaLa note(s) candidate(s) déjà existante(s)."
} catch {
    Write-ConsolidationLog "Vérification avant écriture : ÉCHEC $($_.Exception.Message) (consolidation écrite sans ce filet)."
}

# ============================================================
# 6. Écriture dans inbox/_proposed/ (proposition, pas mémoire durable)
# ============================================================
if (-not (Test-Path $PROPOSED_DIR)) {
    New-Item -ItemType Directory -Path $PROPOSED_DIR -Force | Out-Null
    Write-ConsolidationLog "Dossier créé : $PROPOSED_DIR"
}
$outputFile = Join-Path $PROPOSED_DIR "$DATE-consolidation.md"
if (Test-Path $outputFile) {
    $outputFile = Join-Path $PROPOSED_DIR "$DATE-$(Get-Date -Format 'HHmm')-consolidation.md"
}
[System.IO.File]::WriteAllText($outputFile, $consolidationText, [System.Text.UTF8Encoding]::new($false))
Write-ConsolidationLog "OK : consolidation déposée dans $outputFile ($($consolidationText.Length) caractères). À relire avant toute intégration."
