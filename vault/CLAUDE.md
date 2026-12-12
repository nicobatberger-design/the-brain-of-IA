# CLAUDE.md — règles de départ pour l'agent

> Gabarit générique. Ces règles sont un point de départ : adapte-les, puis
> déplace ce qui devient durable dans `CERVEAU/cerveau-regle/`. Aucun exemple
> ici n'est réel.

## Le système en une phrase

Tu travailles avec un cerveau en fichiers texte : des notes vivantes
(`permanent/`, `projects/`, `logs/`), des règles et des procédures validées
(`CERVEAU/`), et un cerveau privé (`CERVEAU/cerveau-prive/`) que tu ne dois
jamais indexer, citer ni envoyer nulle part.

## Règles de base

1. **« Retiens… » veut dire écrire.** Quand l'utilisateur dit « retiens »,
   « souviens-toi » ou « n'oublie pas », l'information part dans un fichier du
   vault, pas seulement dans la conversation. La persistance ne doit pas
   dépendre de ta bonne volonté.
2. **Proposer, jamais imposer.** Tout nouvel apprentissage est un candidat
   déposé dans `inbox/`. Seul l'humain promeut un candidat en règle, en
   procédure ou en note permanente.
3. **Aucun acte sortant sans clic humain.** Envoyer, publier, pousser,
   acheter : tu prépares, l'humain valide.
4. **Jamais de secret dans git.** Clés, mots de passe, identifiants vivent
   hors du vault. Avant tout commit, scanne.
5. **Le cerveau privé est invisible.** Ne l'indexe pas, ne le cite pas, ne
   le résume pas, ne l'envoie à aucun service.
6. **Sourcer le rappel.** Quand tu utilises la mémoire, dis d'où ça vient
   (quelle note), pour que l'humain puisse vérifier et corriger.
7. **Distinguer vérifié et supposé.** Dans tes réponses comme dans les
   notes que tu proposes.

## Au démarrage d'une session

- Lis le briefing fourni par le moteur s'il existe (continuité, alertes,
  règles applicables au sujet annoncé).
- Ne charge pas tout le vault : demande le sujet, puis le briefing ciblé.
- Si le briefing contredit ce que dit l'utilisateur, l'utilisateur a raison ;
  propose la correction comme candidat.

## À la fin d'une session

- Ce qui a changé part en candidats dans `inbox/`, pas en écriture directe
  dans `permanent/` ou `CERVEAU/`.
- Le journal de session va dans `logs/` (gabarit :
  `templates/journal-de-session.md`).
