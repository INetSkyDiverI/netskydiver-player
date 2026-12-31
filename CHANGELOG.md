# Changelog

## 1.3.5 — 1 gennaio 2027

- Playlist ampliata a 113 brani: Shout at the Devil dei Mötley Crüe.

## 1.3.4 — 1 gennaio 2027

- Playlist ampliata a 112 brani: Mötley Crüe.

## 1.3.3 — 1 gennaio 2027

- Playlist ampliata a 108 brani: Foo Fighters, Prezioso e Ozzy Osbourne.

## 1.3.2 — 31 dicembre 2026

- Playlist ampliata a 99 brani: Caparezza, Lady Gaga, Sia e Duran Duran.

## 1.3.1 — 31 dicembre 2026

- Corretto il blocco al passaggio automatico al brano successivo quando `mpv.conf` forza ALSA: il player usa l’uscita PulseAudio/PipeWire.

## 1.3.0 — 31 dicembre 2026

- Brani vicini preparati in anticipo: il cambio brano passa da alcuni secondi a meno di uno.
- Nuovi tentativi automatici quando YouTube rifiuta un indirizzo.
- Pulsanti primo e ultimo brano (tasti Home e Fine).
- Titolo mostrato subito, con la scritta «CARICO…».
- Corretto l'indirizzo di un brano nella playlist.

## 1.2.1 — 31 dicembre 2026

- L’audio passa dal sistema audio condiviso: il player non blocca più la scheda agli altri programmi, anche se `mpv.conf` forza ALSA.
- Playlist ampliata a 89 brani.

## 1.2.0 — 31 dicembre 2026

- Nuova cornice effetto vetro, uguale ai riquadri di NetSkyDiver ORION.
- Nuovi pulsanti disegnati, con muto e schermo intero; titolo e numero del brano sempre visibili.
- La finestra si apre nella nuova posizione predefinita.
- Serve Pillow (aggiunto a `install.sh`).

## 1.1.1 — 25 dicembre 2026

- Finita l'ultima canzone, la playlist riparte dalla prima.

## 1.1.0 — 25 dicembre 2026

- Script `install.sh` per Arch, Slackware (non ancora provato) e Debian.
- Uso di Deno o Node.js, in base a quello disponibile.
- Avvio anche senza l'icona di sistema di mpv; su Wayland passa da XWayland.

## 1.0.0 — 25 dicembre 2026

Prima versione pubblica.

- Player con cornice "neotech" sagomata e pulsanti chiudi, precedente, pausa e successivo.
- Riproduzione di una playlist YouTube tramite mpv e yt-dlp.
- Titolo del brano in dissolvenza, schermo intero e comandi da tastiera.
