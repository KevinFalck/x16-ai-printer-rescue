# 🖨️ X16 AI Printer Rescue (Guide Français)

> English documentation: [README.md](README.md)

Répare l'erreur **« Échec de la génération »** des mini-imprimantes thermiques IA **Shenzhen X16** (puce JieLi `AC7911BB`, nom Bluetooth `Audio Print-XXXX`, app **Tiny Print / FrogToSea**) en branchant le **vrai bouton vocal physique** sur ta propre clé **Gemini API** avec impression directe en **Bluetooth LE**.

## Pourquoi ça tombe en panne ?
Le 25–26 décembre 2026, plusieurs serveurs cloud FrogToSea utilisés par le boîtier sont tombés en panne (`textToPic:6712`, `styleFilter:6000`, `rtosWebSocket:9000` en `Connection refused`, et `AiComment:6059` bloqué `>15 s` sur `/getTime?` et `/toSpeech?`). Tout le protocole étant en **HTTP en clair**, ce serveur local prend le relais instantanément.

## Démarrage en 2 minutes

```bash
git clone https://github.com/KevinFalck/x16-ai-printer-rescue.git
cd x16-ai-printer-rescue
./setup.sh
```

1. Édite `.env` (jamais commité sur Git) :
   ```env
   GEMINI_API_KEY=ta_cle_google_ai_studio
   PRINTER_IP=192.168.0.XXX   # IP locale de l'imprimante (souvent nommée AC79NN sur le routeur)
   ```
2. Dans ton routeur (**LAN → Serveur DHCP**) :
   - **DNS principal :** l'IP locale de ton Mac/Linux
   - **DNS secondaire :** l'IP de ton routeur *(filet de sécurité pour tous les autres appareils)*
3. Redémarre l'imprimante une fois, puis lance :
   ```bash
   ./run_server.sh
   ```
   *(1ère fois sur macOS : autorise l'accès **Bluetooth** pour Terminal dans Réglages Système.)*
4. Appuie sur le **bouton vocal physique**, dis *« un dragon qui mange une pizza »* : le coloriage **plein format `384 px`** sort tout seul en ~10 secondes (~0,03 € par dessin) !

## Commandes utiles

```bash
./switch_mode.sh status             # Vérifie si les serveurs officiels sont de retour
./switch_mode.sh official           # Rebascule vers FrogToSea officiel (sans toucher au routeur)
./switch_mode.sh gemini             # Revient sur Gemini local
./capture_official_tospeech.sh      # Teste AiComment (/getTime & /toSpeech)
```

Pour restaurer totalement ton réseau : vide simplement les champs DNS principal/secondaire dans le serveur DHCP du routeur et fais `Ctrl+C`.

## Alerte automatique macOS (toutes les 3 heures)

Le script `check_and_notify.py` vérifie en arrière-plan `AiComment/getTime?` (`3.144.26.214:6059`), `textToPic:6712`, `styleFilter:6000` et `rtosWebSocket:9000`. Dès que `AiComment` ou `textToPic` revient en ligne, il :
1. Envoie une **notification macOS avec son** (`"Glass"`),
2. Capture automatiquement les vraies réponses JSON de `POST /getTime?` et `POST /toSpeech?` dans `official_recovery_capture.txt`.

### Activer l'alerte toutes les 3 h (`LaunchAgent`)
Crée `~/Library/LaunchAgents/com.x16.frogtosea-monitor.plist` (remplace `/CHEMIN/VERS/x16-ai-printer-rescue` par le chemin réel de ton dossier) :

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>com.x16.frogtosea-monitor</string>
  <key>ProgramArguments</key>
  <array>
    <string>/CHEMIN/VERS/x16-ai-printer-rescue/.venv/bin/python</string>
    <string>/CHEMIN/VERS/x16-ai-printer-rescue/check_and_notify.py</string>
  </array>
  <key>StartInterval</key>
  <integer>10800</integer>
  <key>RunAtLoad</key>
  <true/>
  <key>StandardOutPath</key>
  <string>/dev/null</string>
  <key>StandardErrorPath</key>
  <string>/CHEMIN/VERS/x16-ai-printer-rescue/monitor.err.log</string>
</dict>
</plist>
```

Puis active-la :
```bash
launchctl bootstrap "gui/$(id -u)" ~/Library/LaunchAgents/com.x16.frogtosea-monitor.plist
```

### Commandes de suivi & désactivation
```bash
./.venv/bin/python check_and_notify.py --test-notify   # Tester la notification macOS
cat monitor.log                                        # Voir l'historique des vérifications
launchctl bootout "gui/$(id -u)/com.x16.frogtosea-monitor" && rm -f ~/Library/LaunchAgents/com.x16.frogtosea-monitor.plist
```

## Nouveautés : Mini BD, Cartes & Marge de découpe
- **Mode Histoire (`netType=12` / `10`) → vraie Mini BD 4 cases :** aventure complète en 4 actes avec cartouches narratifs, **dialogues à 2 personnages** en grosses bulles (`20–22 px` gras), onomatopées (`AHOY !`, `PLOP !`, `YOUPI !`), morale finale et 4 dessins générés en parallèle (`STORY_PANELS=4` par défaut, réglable `1` à `6` dans `.env`).
- **Impression BLE ultra-fiable (`ble_printer.py`) :** écritures alignées sur des trames `0xA2` complètes (`2 × 56 = 112` octets, aucune ligne coupée entre deux paquets), rythme adapté à la densité noire et micro-pause toutes les `100` lignes.
- **Voix française naturelle (`tts_helper.py`) :** pendant la génération et l'impression, l'imprimante **raconte le dessin en vrai français** (voix `fr-FR-EloiseNeural` via `edge-tts`, MP3 `24 kHz` mono identique au format officiel FrogToSea, gratuit, avec repli macOS `say`). Désactivable avec `TTS_ENABLED=false` dans `.env`.
- **Vrai schéma officiel `aiPicUrl` (27 déc. 2026) :** `server.py` renvoie exactement le JSON officiel `/getTime?` et `/toSpeech?` (`aiPicUrl`, `typeId: 3`, `audioData: []`, `isPrint: 0`, `isPlay: 0`, `code: 4`) pour afficher le vrai dessin Gemini sur l'écran de l'imprimante (fini *« Échec de la génération »* !). Réglage optionnel `BLE_AUTO_PRINT=false` dans `.env` pour tester l'impression Wi-Fi native sans Bluetooth, et `./switch_mode.sh official` à tout moment pour revenir sur FrogToSea.
- **Confort & fiabilité :**
  - **Reformulation visuelle automatique** si un modèle d'image renvoie une réponse vide sur un nom propre/marque (`gemini_client.py`).
  - **Rechargement à chaud** : toute modification d'un `.py` ou `.env` est vérifiée puis rechargée automatiquement sans couper `dns_relay.py` ni redemander `sudo`.
  - **Compteur de coût persistant** (`usage_stats.py`, consultable aussi en CLI) : résumé *Aujourd'hui / 7 jours / Total* affiché au démarrage et après chaque impression.
- **Cartes de connaissance (`netType=9`) → vraie Fiche Découverte :** grande illustration, grille de **3 chiffres clés** (auto-ajustée), **4 faits détaillés (`21 px`)**, encadré **« Fait incroyable ! »**, **Mini Quiz avec réponse à l'envers** et encadré *« À retenir »*.
- **Découpage papier (`netType=7`) :** dessin simple façon coloriage entouré automatiquement d'un **contour en pointillés réguliers épousant exactement la silhouette** + petite **icône ciseaux** (`styles.py`).
- **Post-it (`netType=8`) :** cadre pense-bête avec petit dessin et lignes pointillées.
- **Marge de découpe (`BLE_FEED_LINES=135`) :** avance papier d'environ `17 mm` découpée en paquets `0xA1` de `120` lignes max pour ne plus couper le bas du dessin sans gaspiller de papier.

## Détails complets
Voir [README.md](README.md) pour le schéma Mermaid, les 10 styles (`netType` 1–12), le sweet spot coût/vitesse (`gemini-3-flash-preview` voix enfant + `gemini-3.1-flash-lite-image` ~0,03 €/dessin), le protocole HTTP/BLE documenté et le dépannage (`HTTP 402`, permissions Bluetooth macOS).
