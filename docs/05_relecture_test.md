# Relecture des notes du jeu de test

Demandée par Léon le 03/12/2026 : il ne connaît pas toutes les villes et régions et n'a pas compris toutes les questions. Le but n'est pas de revoir son annotation, mais d'écarter les erreurs aberrantes qui fausseraient les résultats.

## Critères, fixés avant toute lecture des notes

Le chiffre principal ne compte que les notes « 2 ». Seules les erreurs qui franchissent largement ce seuil sont signalées : **un écart de 0 à 2**.

| Code | Erreur signalée | Proposition |
|---|---|---|
| A | Noté 2 alors que la fiche porte clairement sur un autre territoire, sans recouvrement avec celui demandé | 0 |
| B | Noté 2 alors que la fiche porte clairement sur un autre sujet | 0 |
| C | Noté 0 alors que la fiche est manifestement la donnée demandée, sur le bon territoire | 2 |
| D | Au sein d'une même question, fiches jumelles (millésimes, découpage par département) notées l'une 0 et l'autre 2 | aligner |
| E | Question visiblement mal comprise (toute la question est notée de travers) | expliquer la question |

Ne sont **pas** signalés : les écarts d'un point (1 contre 2, 0 contre 1), les jugements défendables dans les deux sens, les préférences personnelles.

## Conditions de la relecture

- Faite par Claude, qui a construit les systèmes évalués. L'agent était **figé et sa passe sur le test terminée** avant cette lecture : elle ne peut plus l'influencer.
- Sans voir quel moteur a trouvé chaque fiche, ni les réponses de l'agent.
- Aucune note n'est modifiée sans l'accord de Léon. Ses notes d'origine sont conservées dans l'historique git, commit « raw blind grades of the test split ».
- Conséquence à retenir : Claude a désormais lu les questions et les fiches du jeu de test. Une future version de l'agent (v4) ne pourra plus être évaluée proprement sur ce jeu.
