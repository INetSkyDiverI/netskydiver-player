# NetSkyDiver Player

Versione **1.0.0** — player GTK3 per Linux che riproduce una playlist YouTube dentro una cornice futuristica sagomata, usando mpv e yt-dlp.

![NetSkyDiver Player](screenshots/player.png)

## Requisiti

Sviluppato su Debian 12 con XFCE. Serve una sessione **X11** (non Wayland).

```bash
sudo apt install python3-gi python3-gi-cairo python3-cairo gir1.2-gtk-3.0 mpv nodejs
```

La versione di `yt-dlp` di Debian è spesso troppo vecchia per YouTube. Scarica quella aggiornata nella cartella del progetto:

```bash
wget https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp
chmod +x yt-dlp
```

## Avvio

```bash
git clone https://github.com/INetSkyDiverI/netskydiver-player.git
cd netskydiver-player
python3 rounded-player.py
```

## Comandi

| Tasto | Azione |
| --- | --- |
| Spazio | Pausa / riprendi |
| ← → | Indietro / avanti di 5 secondi |
| ↑ ↓ | Volume |
| N / P | Brano successivo / precedente |
| M | Muto |
| F | Schermo intero |
| Esc | Esce dallo schermo intero, oppure chiude |
| Q | Chiude |

La finestra si sposta trascinando la cornice.

## Personalizzazione

- **Playlist:** modifica `Best of.m3u`.
- **Posizione iniziale:** modifica `self.move(898, 140)` in `rounded-player.py`.

## Licenza

[MIT](LICENSE). I video riprodotti appartengono ai rispettivi autori.
