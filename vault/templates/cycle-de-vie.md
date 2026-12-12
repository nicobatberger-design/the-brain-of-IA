# Cycle de vie d'une note

Une note traverse des états ; elle ne saute jamais d'étape sans validation.

1. **Candidat** (`inbox/`) : proposé par le système ou déposé à la main.
   Rien ici n'est encore de la mémoire durable.
2. **Validé** : tu as relu et promu la note vers `permanent/`,
   `projects/`, `CERVEAU/cerveau-regle/` ou `CERVEAU/cerveau-procedures/`.
3. **Vivant** : la note est reliée ([[wikilinks]]), citée par le briefing,
   corrigée quand elle devient fausse.
4. **Remplacé** : une note plus récente prend le relais ; l'ancienne le dit
   en tête et pointe vers la nouvelle. On ne réécrit pas l'histoire.
5. **Archivé** : le sujet est clos. La note sort des index actifs mais
   reste lisible.

Règle d'or : le système propose les transitions, tu valides.
