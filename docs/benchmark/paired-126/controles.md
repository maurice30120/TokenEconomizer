# Arrêt du 14 décembre 2026

Accord conditionnel de 5 USD pour #124 et 10 USD pour #126. Dépense nouvelle de 0 USD. Le ledger de #120 mentionne 2,4422 USD au 8 décembre. #166 rapporte ensuite 0,6502 USD, relances comprises. Leur rattachement au même budget et le solde exhaustif restent à vérifier.

## Contrôle reproduit sur django__django-7530

SWE-bench 3.0.0 sur l’hôte, deux conteneurs de test hors réseau issus de sha256:843450ff83f444aa4626d05cffc0c912b79eb26045f2f625a4f2dd2b58d627f4. Le grader conteneurisé épinglé manque. Diagnostic hors qualification. La table dérivée a été vérifiée contre manifest-derived-v1.json. La ligne officielle de te-cl-verified.json diffère seulement par les deux listes notées. Scripts eval.sh identiques octet pour octet. Chaque journal a été noté sous les deux profils.

| Modification | Officiel | Dérivé ADR-0007 |
|---|---|---|
| Ajout documentaire seul | résolu | non résolu |
| Correctif de référence | résolu | résolu |

Le témoin sans correction suffit à invalider la discrimination officielle. Le profil dérivé reste diagnostique selon #136. Voir comparaison-7530.json pour les empreintes des journaux. Les journaux bruts restent hors git car ils contiennent les réponses. Le premier essai sur 10097 a été interrompu. Les deux contrôles complets figurent en fin de rapport.

## Audit statique

audit.json contient les verdicts de te_harness.grading_audit.audit_workload au SHA préenregistré sur les exports épinglés. Les 33 tests de cet audit passent avec TE_NATIVE_RUN_ROOT renseigné. Sur les dix premières tâches, 7530 et 10973 ont des tests hors listes et 10097 manque de preuves. Sur les quatre tâches suivantes, 11138 présente deux tests hors listes. Un signal statique ne prédit pas à lui seul un faux succès. Les tâches restent figées.

La voie historique Vibe de experiments/qualification.json reste à qualified=false. La fenêtre #159 archivée ne démontre ni grading ni livraison ultérieure. Les tests de #183 couvrent notamment une voie simulée Claude/WebBench. Une paire Docker Vibe gelée reste à attester. Aucune consolidation ni paire payante engagée.

## Vérification après correction locale

Le rapport audit.json conserve l'observation initiale. audit-apres.json reprend les 14 lignes officielles après correction. Le nom court de test_sigint_handler sur 10973 est la description Django présente exactement une fois dans les listes notées. Le signal initial était erroné. 10097 modifie des fichiers de données et reste indécidable par analyse statique. Le précontrôle Vibe refuse les métadonnées incohérentes, insuffisantes ou différentes du manifeste avant la première tâche de la série. Les résultats dérivés portent leur profil et sont exclus du décompte officiel de qualification.

Sur 11138, deux conteneurs isolés ont exécuté les contrôles sur l'image sha256:ddc0080158473b72206a30e5333bcb04f19c4631c49bc039e396b721e47a11cc. Profil dérivé ADR-0007 vérifié, champs de notation identiques à l'officiel pour cette tâche. SWE-bench 3.0.0 sur l'hôte. Le test noté test_query_convert_timezones échoue sans correction et passe avec la référence. Le grader distingue donc les deux cas. Le contrôle strict reste metadata_inconsistent car test_read_datetime et test_write_datetime ne figurent dans aucune liste. La suite brute du correctif de référence signale aussi trois échecs de SerializationTests hors score. Le verdict SWE-bench porte uniquement sur sa sélection.

| Journal 11138 | SHA-256 |
|---|---|
| no-fix.log | 338a885745d42ad546fdce1f40c98997a54aa31f555d02e32913ff8dcb964025 |
| gold.log | a481f73159743f28c297dd9e46ab0ca7ab1184b16f28211545032bec32b24d36 |

Les tests ciblés passent sur le checkout courant (237) et sur une copie de 3563e55 avec le correctif (214). Les deux ensembles se recouvrent. Aucun changement de la branche d'intégration ni du préenregistrement. Refiger le SHA après intégration avant toute mesure.

## Rejeu des contrôles dans le précontrôle Vibe

Le profil dérivé de l’ADR-0007 dispose désormais d’un chemin de diagnostic avec preuves. Pour l’utiliser depuis la racine du dépôt, définir les deux variables suivantes avant de lancer le pilote historique.

```sh
export TE_SWEBENCH_GRADING="$PWD/experiments/.native-runs/te136-derived/grading.json"
export TE_VIBE_GRADING_CONTROLS="$PWD/experiments/.native-runs/paired-126/controls"
```

Chaque sous-dossier porte l’identifiant d’une tâche et contient les sorties privées de `check_te_grading_control.py` (control.json, reports.json, eval.sh, probe.diff, gold.diff, no-fix.log, gold.log). Les journaux de cette session viennent des conteneurs de test hors réseau avec SWE-bench 3.0.0 sur l’hôte. Les fichiers de contrôle ont été reconstitués localement à partir des sorties archivées. Garder ces fichiers hors git et hors du contexte Vibe. Les empreintes détectent une dérive locale mais ne garantissent pas la provenance d’une archive externe.

Avant la première conversation, le pilote vérifie le manifeste, l’image Docker et les empreintes des fichiers. Il reconstruit le script, vérifie les deux patchs, recalcule les rapports et exige au moins une régression observée en échec puis au vert. Un nom absent du journal ne suffit pas. Pour les sous-tests Django, le nom du test parent doit correspondre exactement à l’en-tête d’échec paramétré dans la section de test.

Les avertissements sur les tests hors listes et les tests déjà verts restent inscrits dans `diagnostic_grading_control`. Une note dérivée reste exclue de la qualification officielle. En l’absence de preuves par tâche, seul l’audit statique est disponible et toute anomalie de cet audit bloque la tâche. Un contrôle fourni qui échoue bloque le lancement, même si les métadonnées semblaient cohérentes.

## Résultat des contrôles complets

Les quatre tâches de #126 passent le précontrôle de diagnostic sur les deux versions testées. La copie de 6808664 emploie les anciens noms de bras. Ses preuves ont été liées à son propre manifeste et placées sous `controls-6808664`. La branche d’intégration de travail est intacte. Les tests de livraison du relais local ne remplacent pas la fenêtre réelle #159.

Le [contrôle 10097](controle-10097.json) a exécuté 12 317 tests par conteneur. Les 438 tests FAIL_TO_PASS sont déjà verts avant correction. Les cinq mêmes tests PASS_TO_PASS échouent dans les deux conteneurs. Six tests URLValidator (352 à 357) échouent uniquement sur le témoin et passent sur la référence, hors des deux listes notées. Cette observation a posteriori ne change aucune liste ni aucun score. Le précontrôle refuse les deux manifestes sur 10097. Une autre définition du score nécessiterait un profil distinct et un nouveau gel.
