# Gemini seul comparé aux règles

Méthode : texte lu par OCR (ou directement dans le PDF), masqué (e-mail, téléphone, IBAN, numéros), puis envoyé à gemini-flash-lite-latest avec la consigne de `ia_documents.avis_gemini`. Un document sans texte lisible (moins de 5 mots) est classé photo sans appel, comme dans la brique.
Durée : 97.6 s pour 10 documents, attente de 7 s comprise entre deux appels

| Méthode | Type de pièce reconnu |
|---|---|
| Règles + OCR | 10/10 |
| Gemini seul | 10/10 |

## Détail

| Document | Attendu | Gemini | Confiance Gemini | Règles |
|---|---|---|---|---|
| 01 facture televiseur.jpg | justificatifs | ✓ justificatifs | 1.00 | ✓ justificatifs |
| 02 ticket bricolage.jpg | justificatifs | ✓ justificatifs | 0.95 | ✓ justificatifs |
| 03 rib.pdf | rib | ✓ rib | 1.00 | ✓ rib |
| 04 carte identite.jpg | identite | ✓ identite | 1.00 | ✓ identite |
| 05 attestation pret.pdf | pret | ✓ pret | 1.00 | ✓ pret |
| 06 attestation propriete.pdf | propriete | ✓ propriete | 1.00 | ✓ propriete |
| 07 devis peintre.jpg | devis | ✓ devis | 1.00 | ✓ devis |
| 08 attestation pompiers.png | pompiers | ✓ pompiers | 1.00 | ✓ pompiers |
| 09 releve de compte.pdf | releves | ✓ releves | 1.00 | ✓ releves |
| 10 photo degats.jpg | photos | ✓ photos | 1.00 | ✓ photos |

## Erreurs de Gemini, une par une

Aucune erreur.
