# NetSkyDiver Player

Versione **1.3.0** — player GTK3 per Linux che riproduce una playlist YouTube in una cornice effetto vetro, la stessa dei riquadri di [NetSkyDiver ORION](https://github.com/INetSkyDiverI/ORION-Desktop-System), usando mpv e yt-dlp.

![NetSkyDiver Player](screenshots/player.png)

## Installazione (Arch, Slackware, Debian)

```bash
git clone https://github.com/INetSkyDiverI/netskydiver-player.git
cd netskydiver-player
./install.sh
python3 rounded-player.py
```

Lo script installa i pacchetti necessari e scarica nella cartella del progetto la versione autonoma di `yt-dlp` e, se manca un runtime JavaScript adatto, Deno.

- **Arch:** tutto dai repository ufficiali. Installazione e riproduzione provate.
- **Slackware:** pensato per un'installazione completa. Su 15.0 lo script compila mpv da SlackBuilds.org. **Non ancora provato.**
- **Debian 12:** è il sistema su cui il player è stato sviluppato (lo script di installazione non è stato provato qui).

Serve **X11**; su un desktop Wayland il player passa da XWayland.

## Comandi

| Tasto | Azione |
| --- | --- |
| Spazio | Pausa / riprendi |
| ← → | Indietro / avanti di 5 secondi |
| ↑ ↓ | Volume |
| N / P | Brano successivo / precedente |
| Home / Fine | Primo / ultimo brano |
| M | Muto |
| F | Schermo intero |
| Esc | Esce dallo schermo intero, oppure chiude |
| Q | Chiude |

Sulla cornice ci sono i pulsanti **primo brano**, **precedente**, **pausa/riprendi**, **successivo**, **ultimo brano**, **muto**, **schermo intero** e **chiudi**, con il titolo e il numero del brano. Se è installato ORION, dietro il vetro si vede il suo sfondo sfocato.

La finestra si sposta trascinando la cornice.

## Cambio brano rapido

Mentre ascolti, il player prepara in sottofondo i brani vicini, il primo e l'ultimo: quando sono pronti partono quasi subito. Gli indirizzi preparati vengono controllati con `ffprobe` (arriva con ffmpeg) e conservati in `~/.cache/rounded-player/` finché non scadono. Se YouTube ne rifiuta uno, il player riprova da solo.

## Personalizzazione

- **Playlist:** modifica `Best of.m3u`.
- **Posizione iniziale:** modifica `POSITION = (831, 240)` in `rounded-player.py`.

## Licenza

[MIT](LICENSE). I video riprodotti appartengono ai rispettivi autori.
