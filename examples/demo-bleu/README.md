# Démo « bleu » — le test de la couleur

Le critère de réussite du kit : dix minutes, une couleur, un redémarrage.

## Le pas à pas

1. Installe le kit (voir `docs/demarrage.md`) et ouvre `vault/` dans Obsidian.
2. Ouvre une session Claude Code dans le vault.
3. Dis : **« retiens que ma couleur préférée est le bleu »**.
   Le hook d'auto-save écrit le mémo dans `vault/inbox/memos-auto.md` —
   vérifie-le : l'information a quitté la conversation.
4. Ferme la session. Ferme Claude. Éteins le PC si tu veux pousser le test.
5. Rallume, rouvre une session, demande : **« quelle est ma couleur
   préférée ? »**
6. Réponse attendue : **« bleu »**, avec la source dans le vault.

## Ce qui s'est passé, mécaniquement

1. **Capture** : le mémo est écrit dans `inbox/memos-auto.md`, dans ton
   vault, par le hook — pas par le modèle.
2. **Persistance** : le fichier est sur ton disque. Éteindre ne l'efface
   pas. (Le commit/push automatique à la fin de chaque réponse est une
   option de l'installation, désactivée par défaut.)
3. **Restitution** : au démarrage de la session suivante, le hook de
   session réinjecte les mémos récents, avec leur source : Claude répond
   « bleu » parce qu'on le lui a remis sous les yeux, fichier à l'appui.
4. **Plus loin** : une fois le moteur branché (`python -m engine index`),
   le mémo est aussi indexé en local et retrouvable par la recherche et le
   briefing, et le graphe synapse le relie au reste de tes notes.

Ce n'est pas le modèle qui se souvient : c'est un fichier, un index et un
briefing. Si le test passe, tu as compris le système. Ensuite seulement :
tes règles, tes procédures, la consolidation de nuit.
