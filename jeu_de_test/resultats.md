# Résultats de la brique d'IA sur le jeu de test

Méthode : règles + OCR Tesseract, sans appel externe (langues : fra+eng)
Durée : 6.1 s pour 10 documents (0.6 s par document)

| Mesure | Score |
|---|---|
| Type de pièce reconnu | **10/10** (100 %) |
| Montant lu (documents qui en ont un) | 3/3 |
| Date lue (documents qui en ont une) | 6/6 |

## Détail document par document

| Document | Attendu | Prédit | Confiance | Lecture | Montant lu | Date lue |
|---|---|---|---|---|---|---|
| 01 facture televiseur.jpg | justificatifs | ✓ justificatifs | 1.00 | ocr | 688.9 | 2023-03-14 |
| 02 ticket bricolage.jpg | justificatifs | ✓ justificatifs | 0.75 | ocr | 124.4 | 2025-09-02 |
| 03 rib.pdf | rib | ✓ rib | 1.00 | ocr | – | – |
| 04 carte identite.jpg | identite | ✓ identite | 1.00 | ocr | – | – |
| 05 attestation pret.pdf | pret | ✓ pret | 1.00 | ocr | – | 2026-10-06 |
| 06 attestation propriete.pdf | propriete | ✓ propriete | 1.00 | ocr | – | 2026-10-21 |
| 07 devis peintre.jpg | devis | ✓ devis | 0.87 | ocr | 5775.0 | 2026-10-15 |
| 08 attestation pompiers.png | pompiers | ✓ pompiers | 1.00 | ocr | – | 2026-07-23 |
| 09 releve de compte.pdf | releves | ✓ releves | 1.00 | ocr | – | 2026-09-01 |
| 10 photo degats.jpg | photos | ✓ photos | 0.70 | ocr | – | – |

## Matrice de confusion (lignes : attendu, colonnes : prédit)

| | devis | identite | justificatifs | photos | pompiers | pret | propriete | releves | rib |
|---|---|---|---|---|---|---|---|---|---|
| **devis** | 1 |  |  |  |  |  |  |  |  |
| **identite** |  | 1 |  |  |  |  |  |  |  |
| **justificatifs** |  |  | 2 |  |  |  |  |  |  |
| **photos** |  |  |  | 1 |  |  |  |  |  |
| **pompiers** |  |  |  |  | 1 |  |  |  |  |
| **pret** |  |  |  |  |  | 1 |  |  |  |
| **propriete** |  |  |  |  |  |  | 1 |  |  |
| **releves** |  |  |  |  |  |  |  | 1 |  |
| **rib** |  |  |  |  |  |  |  |  | 1 |

## Erreurs, une par une

Aucune erreur sur ce jeu de test.
