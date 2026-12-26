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

## Détails complets
Voir [README.md](README.md) pour le schéma Mermaid, les 10 styles (`netType` 1–10), le sweet spot coût/vitesse (`gemini-3-flash-preview` voix enfant + `gemini-3.1-flash-lite-image` ~0,03 €/dessin), le protocole HTTP/BLE documenté et le dépannage (`HTTP 402`, permissions Bluetooth macOS).
